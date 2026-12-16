import importlib.util
import ipaddress
import logging
import os
import re
import secrets
import sys
import warnings
from pathlib import Path

from pydantic import field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.ml_decision_thresholds import (
    TEXT_BILINGUAL_DECISION_THRESHOLD,
    TEXT_BILINGUAL_REVIEW_THRESHOLD,
)

# P1-E 修复：使用 logger 替代 print()，便于生产环境统一日志收集
logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]
DEFAULT_SQLITE_URL = f"sqlite+aiosqlite:///{(BACKEND_DIR / 'depression_system.db').as_posix()}"

# 版本号唯一权威源 (Single Source of Truth)：
#   - app_version:      语义化应用版本，声明于下方 Settings 类内 (全仓唯一声明处)
#   - RELEASE_CODENAME: 发布代号，version.py / metrics.py / admin_metrics.py 一律引用此处
# README 与 docs 不再独立维护版本数字，统一以 "见 backend/app/core/config.py" 方式引用；
# 运行时可通过 /api/v1/version 端点查询。
# L-API-1 修复：RELEASE_VERSION 为向后兼容别名 (历史代码引用)，等价于 RELEASE_CODENAME。
# v1.33-hardening-complete (2026-10-06): 相对 v1.32 的增量 —
#   - 安全: requirements.lock 漏洞清零(68 条) / dompurify 3.4.16 / echarts 6.1.0
#   - 正确性: PII 盲索引迁移修复、幂等占位值、告警 P1→P0 状态机卡死、
#             scheduler 超时丢当日 TaskExecution、前端可空字段白屏
#   - 可观测: Sentry 接业务调用点(原零调用)、Celery request_id 传播、
#             指标失败日志提至 warning、escalation 事务持有埋点
#   - 性能: admin 12→1 条SQL、get_active 去 N+1、ML 缓存键加模型指纹
RELEASE_CODENAME = "v1.33-hardening-complete"
RELEASE_VERSION = RELEASE_CODENAME

# Runtime dependency detection (lazy import to avoid DLL init issues on Windows)
_PYTORCH_AVAILABLE: bool | None = None
_TRANSFORMERS_AVAILABLE: bool | None = None
_SKLEARN_VERSION: str | None = None


def _check_pytorch() -> bool:
    global _PYTORCH_AVAILABLE
    if _PYTORCH_AVAILABLE is None:
        if "torch" in sys.modules:
            _PYTORCH_AVAILABLE = True
        else:
            _PYTORCH_AVAILABLE = importlib.util.find_spec("torch") is not None
    return _PYTORCH_AVAILABLE


def _check_transformers() -> bool:
    global _TRANSFORMERS_AVAILABLE
    if _TRANSFORMERS_AVAILABLE is None:
        if "transformers" in sys.modules:
            _TRANSFORMERS_AVAILABLE = True
        else:
            _TRANSFORMERS_AVAILABLE = importlib.util.find_spec("transformers") is not None
    return _TRANSFORMERS_AVAILABLE


def _get_sklearn_version() -> str | None:
    global _SKLEARN_VERSION
    if _SKLEARN_VERSION is None:
        # On Windows, importing sklearn may crash with exit -1073741510
        # due to DLL initialization issues. Skip the import on Windows.
        if sys.platform == "win32":
            _SKLEARN_VERSION = None
        else:
            try:
                import sklearn

                _SKLEARN_VERSION = sklearn.__version__
            except ImportError:
                _SKLEARN_VERSION = None
    return _SKLEARN_VERSION


# Backward-compatible module-level constants
# OPT-P3-003: find_spec 仅做包发现、不触发导入，无 Windows DLL 风险（真正的 DLL
# 风险在 sklearn 的实际 import，见 _get_sklearn_version 的延迟策略）。
# 注意：backend/tests/test_pytorch_optional_dependency.py 直接消费这两个常量，
# 属于受测试保护的对外契约，勿删。
PYTORCH_AVAILABLE = _check_pytorch()
TRANSFORMERS_AVAILABLE = _check_transformers()

# H-Core-5 修复：SKLEARN_VERSION 已迁移为 Settings 类的 @property，
# 并通过模块级 __getattr__ 提供向后兼容的 `from app.core.config import SKLEARN_VERSION` 访问。
_INSECURE_KEYS = {
    "",
    "change-this-to-a-random-secret-key",
    "depression-warning-system-secret-key-2024",
    "CHANGE_ME_generate_with_python_secrets_token_urlsafe_32",
}

# AUDIT-2026-09-30-P1-6: 生产环境 HS256 密钥强度下限。
# 说明：这里只做**下限**检查，不做"密码复杂度打分"。HS256 的密钥直接参与 HMAC，
# 其抗离线爆破能力由长度与字符空间共同决定，故按「长度 + 字符类别数」两级判定。
_MIN_JWT_SECRET_LENGTH = 32
# 仅含 2 类字符时（如纯 hex 密钥：小写 + 数字）要求的补偿长度。
# 64 位 hex = 256 bit 熵，强度足够，不应被误杀；但 32 位 hex 只有 128 bit 且易被字典命中。
_MIN_JWT_SECRET_LENGTH_WHEN_LOW_ENTROPY = 48

# AUDIT-2026-10-06 (P1-3): 允许回落「开发用默认凭据」的环境白名单。
# 刻意不含 staging / uat / prod —— 对外部署必须显式配置凭据，
# 否则任何知道公开常量的人都能拉全量指标或注入伪造告警。
# 判定入口统一为 Settings.dev_credentials_allowed，避免各调用点各写一份漂移。
_DEV_CREDENTIAL_ENVS = frozenset({"development", "dev", "local", "test", "testing", "pytest"})

# ── 2026-11 安全整改（阶段 0）：部署期配置校验 ──
# 目标：把「配错了但能启动」的部署错误提前到启动期，生产 fail-fast、开发仅告警。
# 判定只用一份实现，避免各调用点漂移。
_COMMIT_HASH_RE = re.compile(r"^[0-9a-f]{40}$")
_PLACEHOLDER_PREFIXES = (
    "change_me",
    "changeme",
    "change-me",
    "replace_me",
    "<",
    "your_",
    "todo",
    "xxx",
)
# 需要做占位值检查的字段（只报字段名，绝不回显字段值）。
_PLACEHOLDER_CHECKED_FIELDS = (
    "jwt_secret_key",
    "pii_encryption_key",
    "pii_previous_keys",
    "alertmanager_webhook_secret",
    "metrics_access_token",
    "grafana_service_token",
    "smtp_password",
)


def _is_placeholder_secret(value: str) -> bool:
    """判断配置值是否为示例/占位值（如 ``change_me_smtp_password``）。"""
    normalized = (value or "").strip().lower()
    if not normalized:
        return False
    return normalized.startswith(_PLACEHOLDER_PREFIXES)


def _is_pinned_commit(revision: str) -> bool:
    """HuggingFace revision 必须是 40 位 commit hash，而不是浮动分支名。"""
    return bool(_COMMIT_HASH_RE.match((revision or "").strip().lower()))


def _validate_jwt_secret_strength(secret: str) -> None:
    """P1-6: 生产环境 HS256 密钥强度校验。

    拒绝三类弱密钥：
    1. 长度 < 32 —— 抗离线爆破能力不足；
    2. 只含 1 类字符（如全小写字母）—— 字符空间过小；
    3. 只含 2 类字符且长度 < 48 —— 例：32 位纯 hex 仅 128 bit 且易被字典命中，
       但 64 位 hex（256 bit）予以放行，避免误杀合法的高熵密钥。
    """
    if len(secret) < _MIN_JWT_SECRET_LENGTH:
        raise ValueError(
            f"JWT_SECRET_KEY is too weak for production: {len(secret)} chars "
            f"(minimum {_MIN_JWT_SECRET_LENGTH}). "
            'Generate a strong key with: python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )

    classes = sum(
        (
            any(c.islower() for c in secret),
            any(c.isupper() for c in secret),
            any(c.isdigit() for c in secret),
            any(not c.isalnum() for c in secret),
        )
    )
    if classes < 2:
        raise ValueError(
            "JWT_SECRET_KEY has too little entropy for production: "
            "it uses a single character class (e.g. all lowercase). "
            'Generate a strong key with: python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )
    if classes < 3 and len(secret) < _MIN_JWT_SECRET_LENGTH_WHEN_LOW_ENTROPY:
        raise ValueError(
            f"JWT_SECRET_KEY has too little entropy for production: only {classes} "
            f"character classes and {len(secret)} chars. Keys with only 2 character "
            f"classes (e.g. hex) must be at least "
            f"{_MIN_JWT_SECRET_LENGTH_WHEN_LOW_ENTROPY} chars. "
            'Recommended: python -c "import secrets; print(secrets.token_urlsafe(32))"'
        )


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        # 2026-11（阶段 0）：密钥文件已迁出仓库。优先读取 ENV_FILE 指向的仓库外文件，
        # 未设置时才回退 backend/.env（仅用于本地开发，CI 会拒绝仓库内 env 文件）。
        env_file=os.environ.get("ENV_FILE")
        or str(Path(__file__).parent.parent.parent / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
        protected_namespaces=("settings_",),
    )

    app_name: str = "Depression Warning System"
    # 全仓唯一的 app_version 声明处 (见文件头 "版本号唯一权威源" 注释)
    app_version: str = "3.1.0"
    app_env: str = "development"

    database_url: str = DEFAULT_SQLITE_URL
    redis_url: str = "redis://localhost:6379/0"

    # M-L 修复：数据库连接池参数可配置化，适配不同部署环境的负载需求
    db_pool_size: int = 20
    db_max_overflow: int = 10
    db_pool_timeout: int = 30
    db_pool_recycle: int = 1800

    # ── STAB-P0-001 修复：数据库熔断器配置 ──
    # 是否启用 DB 熔断器 (关闭后 get_db 不再拦截, 适合测试环境)
    db_circuit_breaker_enabled: bool = True
    # 连续失败次数阈值, 达到后熔断器打开 (拒绝新请求)
    db_failure_threshold: int = 5
    # 熔断器打开后恢复时间 (秒), 经过此时间后进入半开状态
    db_recovery_timeout: int = 30
    # 半开状态允许的最大测试请求数
    db_half_open_max_calls: int = 1

    # ── STAB-P0-002 修复：数据库查询语句级超时 ──
    # PostgreSQL statement_timeout (秒), 0 表示禁用. 慢查询超过此值被自动取消
    # 仅对 PostgreSQL 生效, SQLite 不支持 (忽略此项)
    db_statement_timeout: int = 10

    # ── STAB-P1-002 修复：ML 推理熔断器 + asyncio.wait_for 超时 ──
    # 是否启用 ML 熔断器 (关闭后 predict_* 不再拦截, 适合测试环境)
    ml_circuit_breaker_enabled: bool = True
    # ML 推理连续失败次数阈值, 达到后熔断器打开 (拒绝新请求)
    ml_failure_threshold: int = 5
    # ML 熔断器打开后恢复时间 (秒), 经过此时间后进入半开状态
    ml_recovery_timeout: int = 30
    # ML 半开状态允许的最大测试请求数
    ml_half_open_max_calls: int = 1
    # ML 单次推理超时 (秒), 超过则 asyncio.TimeoutError 并触发熔断器计数
    ml_inference_timeout: int = 5
    # PERF-P2-009: ML 推理结果 Redis 缓存 TTL (秒), 0 表示禁用缓存
    ml_inference_cache_ttl: int = 60

    # ── S3 P4 影子模式: M2 BERT vs 生产 TF-IDF 双跑对拍 ──
    # 影子模式开关 (默认关, 开启后异步对拍不影响生产结果)
    shadow_mode_text_enabled: bool = False
    # 采样率 (1.0 = 全量对拍, 0.1 = 10% 采样, 降低 M2 BERT 推理负载)
    shadow_mode_text_sample_rate: float = 1.0

    # ── R1 训练产物影子对拍: 候选产物 vs 生产模型 ──
    # 激活训练产物的最低影子一致率 (低于则拒绝切换, 除非 force)
    shadow_production_min_agreement: float = 0.75
    # 影子对拍所需最小样本数 (不足则视为证据不足, 不阻塞激活)
    shadow_production_min_samples: int = 20
    # 影子对拍采样率 (1.0 = 全量, 0.1 = 10% 采样)
    shadow_production_sample_rate: float = 1.0

    # ── R2 训练产物自动回退监控 ──
    # 自动回退开关 (开启后后台任务定期检查 PRODUCTION 训练产物健康度)
    registry_auto_rollback_enabled: bool = True
    # 检查间隔 (秒)
    registry_auto_rollback_interval: int = 60
    # 触发自动回退的最低回退率阈值 (回退次数 / 总推理)
    registry_auto_rollback_max_fallback_rate: float = 0.05
    # 触发自动回退所需最小推理样本数 (少于则不判定)
    registry_auto_rollback_min_samples: int = 20
    # 预留项：评估时间窗口 (秒)。当前实现为进程内累计计数
    # （见 shadow_comparison_service.should_auto_rollback），窗口语义尚未实现。
    registry_auto_rollback_window_seconds: int = 3600

    # ── STAB-P1-004 修复：SMTP 邮件熔断器 ──
    # 是否启用 SMTP 熔断器 (关闭后邮件发送不再拦截)
    smtp_circuit_breaker_enabled: bool = True
    # SMTP 连续失败次数阈值, 达到后熔断器打开 (快速失败, 不再尝试连接)
    smtp_failure_threshold: int = 5
    # SMTP 熔断器打开后恢复时间 (秒)
    smtp_recovery_timeout: int = 60
    # SMTP 半开状态允许的最大测试请求数
    smtp_half_open_max_calls: int = 1

    # ── STAB-P1-005 修复：Celery broker 熔断器 ──
    # 是否启用 Celery broker 熔断器 (关闭后 check_celery_worker 不再拦截)
    celery_circuit_breaker_enabled: bool = True
    # broker 连续失败次数阈值, 达到后熔断器打开 (健康检查快速失败)
    celery_failure_threshold: int = 5
    # Celery 熔断器打开后恢复时间 (秒)
    celery_recovery_timeout: int = 30
    # Celery 半开状态允许的最大测试请求数
    celery_half_open_max_calls: int = 1

    # M-L 修复：可观测性缓冲区大小可配置化
    observability_pending_logs_maxlen: int = 1000
    # RES-P1-004: 默认值从 10000 降至 1000, 避免死缓冲区占用过多内存
    observability_max_buffer_size: int = 1000

    # ── STAB-P3-002: WebSocket 单用户最大连接数可配置化 ──
    # 默认 5 个连接 (原硬编码值), 可通过环境变量 WEBSOCKET_MAX_CONNECTIONS_PER_USER 覆盖
    websocket_max_connections_per_user: int = 5
    # RES-P3-004: WebSocket 全局连接上限 (跨所有用户), 超过时拒绝新连接并告警
    # 默认 1000, 可通过环境变量 WEBSOCKET_MAX_GLOBAL_CONNECTIONS 覆盖.
    # 用于防止大量用户同时连接导致内存/文件描述符耗尽.
    websocket_max_global_connections: int = 1000
    # OPT-R3（M-3 修复）：WS 认证与空闲超时由硬编码收敛为配置项，
    # 环境间可调（如弱网客户端可放宽认证超时，长连接场景可调大空闲超时）
    # 默认与原硬编码值一致：认证 10s / 空闲 300s
    websocket_auth_timeout_seconds: float = 10.0
    websocket_idle_timeout_seconds: float = 300.0
    # 已建立连接的账号状态/版本复核间隔；也是 Redis 撤销通知丢失时的兜底上限。
    websocket_auth_recheck_interval_seconds: float = 30.0

    @field_validator("kill_switch_fail_mode")
    @classmethod
    def _validate_kill_switch_fail_mode(cls, v: str) -> str:
        """AUDIT-2026-10-01 (P1-7)：只接受 closed / open / 留空。

        拒绝静默忽略非法值：KILL_SWITCH_FAIL_MODE=Close（大小写）、"false"、
        "closed "（多余空格）这类笔误会让人以为配好了防降级，实际却在走另一条分支。
        与 app_env 校验同一思路：配置写错时启动即报错，而不是运行期才发现。
        """
        mode = (v or "").strip().lower()
        if mode not in ("", "closed", "open"):
            raise ValueError(
                f"KILL_SWITCH_FAIL_MODE 必须是 'closed'、'open' 或留空，得到 {v!r}"
            )
        return mode

    @model_validator(mode="after")
    def apply_env_defaults(self) -> "Settings":
        # CI/部署兼容性：将同步 postgresql:// 协议自动转换为异步 postgresql+asyncpg://
        # create_async_engine 要求 async driver，直接传入 postgresql:// 会抛 InvalidRequestError
        # 仅处理裸 postgresql://，不处理已带 driver 的 postgresql+psycopg2:// 等
        if self.database_url.startswith("postgresql://"):
            self.database_url = "postgresql+asyncpg://" + self.database_url[len("postgresql://") :]
        # M-Core-1 修复说明：本 validator 中对 self.jwt_secret_key / self.pii_encryption_key
        # 的赋值仅在 Settings 实例化时执行（模块级 `settings = Settings()`），
        # 该过程位于应用启动阶段且为单线程，不存在并发突变。Pydantic v2 的 model_validator
        # (mode="after") 在构造完成前不会暴露实例给其他线程，因此此处突变是安全的。
        if self.app_env.strip().lower() == "production" and self.database_url.startswith("sqlite"):
            raise ValueError("DATABASE_URL must be explicitly set in production (cannot use sqlite)")
        if (
            self.app_env.strip().lower() == "production"
            and self.jwt_algorithm.upper() != "RS256"
            and self.jwt_secret_key in _INSECURE_KEYS
        ):
            raise ValueError(
                "JWT_SECRET_KEY is required and must be secure in production "
                "(or switch to RS256 with JWT_PRIVATE_KEY_PATH/JWT_PUBLIC_KEY_PATH). "
                'Generate a strong key with: python -c "import secrets; print(secrets.token_urlsafe(32))"'
            )
        # ISS-040 修复：RS256 模式必须配置私钥/公钥（路径或内联 PEM），
        # 启动时快速失败，避免运行时 _load_private_key 才抛错
        if self.jwt_algorithm.upper() == "RS256" and not self.jwt_private_key_pem and not self.jwt_private_key_path:
            raise ValueError(
                "JWT_ALGORITHM=RS256 requires JWT_PRIVATE_KEY_PEM or JWT_PRIVATE_KEY_PATH. "
                "Generate with: openssl genrsa -out private.pem 2048"
            )
        if self.jwt_algorithm.upper() == "RS256" and not self.jwt_public_key_pem and not self.jwt_public_key_path:
            raise ValueError(
                "JWT_ALGORITHM=RS256 requires JWT_PUBLIC_KEY_PEM or JWT_PUBLIC_KEY_PATH. "
                "Generate with: openssl rsa -in private.pem -pubout -out public.pem"
            )
        # SEC-P1-002 修复：生产环境强制密码重置链接使用 HTTPS
        # 原问题: password_reset_base_url 默认 http://localhost:5173/reset-password
        # 生产环境若未配置或配置为 HTTP, 重置链接中的 token 可被中间人攻击窃取
        if self.app_env.strip().lower() == "production" and not self.password_reset_base_url.lower().startswith("https://"):
            raise ValueError(
                "PASSWORD_RESET_BASE_URL must use HTTPS in production. "
                "HTTP reset links expose password reset tokens to man-in-the-middle attacks. "
                "Set PASSWORD_RESET_BASE_URL to https://your-domain.com/reset-password in .env."
            )
        # AUDIT-2026-09-30-P1-6: 黑名单之外的弱密钥强度校验。
        #
        # 原有的 _INSECURE_KEYS 只能挡住「已知常量」弱密钥（如 "changeme"），
        # 挡不住任意短密钥（如 "abc12345"）—— 后者在生产环境可正常启动。
        # HS256 的密钥长度/熵直接决定签名抗离线爆破能力，故对生产环境追加下限。
        # RS256 下 secret 不参与签名（仅需密钥对），故豁免。
        if (
            self.app_env.strip().lower() == "production"
            and self.jwt_algorithm.upper() != "RS256"
            and self.jwt_secret_key not in _INSECURE_KEYS
        ):
            _validate_jwt_secret_strength(self.jwt_secret_key)
        if self.jwt_secret_key in _INSECURE_KEYS and self.app_env.strip().lower() != "production":
            self.jwt_secret_key = secrets.token_urlsafe(32)
            warnings.warn(
                "⚠️  JWT_SECRET_KEY was empty/insecure — auto-generated a random key for this session. "
                "Set JWT_SECRET_KEY in .env for persistent tokens across restarts.",
                UserWarning,
                stacklevel=2,
            )
        # C-02 修复：将 PII 密钥的开发环境自动生成迁移到 model_validator，
        # 在 Settings 初始化时完成，避免运行时通过 object.__setattr__ 突变（线程不安全）。
        # 生产环境缺失密钥由下方模块级检查拦截；此处仅处理开发环境。
        # P0-1.2: 开发环境持久化自动生成的密钥到 .pii_key 文件, 避免重启后历史 PII 不可解密
        if not self.pii_encryption_key and self.app_env.strip().lower() != "production":
            pii_key_file = BACKEND_DIR / ".pii_key"
            # 优先从持久化文件加载 (保持重启后密钥一致)
            if pii_key_file.exists():
                try:
                    saved_key = pii_key_file.read_text(encoding="utf-8").strip()
                    if saved_key:
                        self.pii_encryption_key = saved_key
                        logger.info(
                            "PII_ENCRYPTION_KEY loaded from %s (dev persistence)",
                            pii_key_file.name,
                        )
                except OSError:
                    logger.warning(
                        "Failed to read PII key file %s, will generate new key",
                        pii_key_file,
                    )
            # 文件不存在或读取失败: 生成新密钥并持久化
            if not self.pii_encryption_key:
                from cryptography.fernet import Fernet

                self.pii_encryption_key = Fernet.generate_key().decode()
                try:
                    pii_key_file.write_text(self.pii_encryption_key, encoding="utf-8")
                    logger.info("PII key persisted to %s (dev only)", pii_key_file.name)
                except OSError:
                    logger.warning("Failed to persist PII key to %s", pii_key_file)
                warnings.warn(
                    "⚠️  PII_ENCRYPTION_KEY 未配置, 已自动生成并持久化到 .pii_key 文件. "
                    "仅用于本地开发. 生产环境必须显式配置 PII_ENCRYPTION_KEY 环境变量.",
                    UserWarning,
                    stacklevel=2,
                )
        # 2026-11 安全整改（阶段 0）：占位值 / 模型 revision / JWT iss-aud 部署期校验
        self._validate_deployment_config()
        # M-Core-2 修复：CORS 通配符校验移到启动时（model_validator）执行一次，
        # 避免每次请求访问 cors_origins_list 属性时重复校验。
        self._validate_cors_origins()
        return self

    def _validate_deployment_config(self) -> None:
        """部署期配置校验（生产 fail-fast，开发仅告警）。

        覆盖四类「能启动但实际没配好」的部署错误：
        1. 密钥/口令仍是 ``change_me`` 之类示例值；
        2. ``MODEL_BERT_REVISION`` 是浮动分支名而非 40 位 commit hash；
        3. ``JWT_ISSUER`` / ``JWT_AUDIENCE`` 未配置（token 可跨服务重放）；
        4. 生产 CORS 含 ``http://`` 明文源（见 ``_validate_cors_origins``）。
        只输出字段名，不回显任何配置值。
        """
        is_production = self.app_env.strip().lower() == "production"

        problems: list[str] = []
        placeholders = [
            name.upper()
            for name in _PLACEHOLDER_CHECKED_FIELDS
            if _is_placeholder_secret(getattr(self, name, "") or "")
        ]
        for url_field in ("database_url", "redis_url"):
            if "change_me" in (getattr(self, url_field, "") or "").lower():
                placeholders.append(url_field.upper())
        if placeholders:
            problems.append(
                "以下配置仍是示例/占位值: " + ", ".join(sorted(set(placeholders)))
            )
        if not _is_pinned_commit(self.model_bert_revision):
            problems.append(
                "MODEL_BERT_REVISION 必须是 40 位 commit hash（当前不是 commit hash）"
            )
        if not self.jwt_issuer.strip():
            problems.append("JWT_ISSUER 未配置")
        if not self.jwt_audience.strip():
            problems.append("JWT_AUDIENCE 未配置")

        # S5：反向代理拓扑必须显式声明并配置受信代理网段，否则后端取到的客户端 IP
        # 恒为代理 IP（全站共享限流桶 + 审计 IP 失真）。BEHIND_REVERSE_PROXY 默认
        # False，不影响直连部署与既有单测；compose 默认拓扑已显式置 true。
        trusted_entries = [
            entry.strip()
            for entry in self.trusted_proxies.split(",")
            if entry.strip()
        ]
        if self.behind_reverse_proxy and not trusted_entries:
            problems.append(
                "BEHIND_REVERSE_PROXY=true 时必须配置 TRUSTED_PROXIES（支持 CIDR，"
                "例如 172.16.0.0/12）"
            )
        for entry in trusted_entries:
            try:
                ipaddress.ip_network(entry, strict=False)
            except ValueError:
                problems.append(f"TRUSTED_PROXIES 含非法条目: {entry}")

        if not problems:
            return
        message = "部署配置校验失败: " + "; ".join(problems)
        if is_production:
            raise ValueError(message + "。生产环境拒绝启动，请修正密钥文件后重试。")
        warnings.warn(
            f"⚠️  {message}（非生产环境仅告警，生产环境会拒绝启动）",
            UserWarning,
            stacklevel=3,
        )

    def _validate_cors_origins(self) -> None:
        """启动时校验 CORS 配置：allow_credentials=True 时禁止通配符 '*'。"""
        raw = self.cors_allowed_origins.strip()
        if not raw:
            return
        origins = [origin.strip() for origin in raw.split(",") if origin.strip()]
        if "*" in origins:
            raise ValueError(
                "CORS 配置错误：allow_credentials=True 时不允许使用通配符 '*'。"
                "请显式配置受信域名列表，例如：https://example.com,https://app.example.com"
            )
        # 2026-11 整改：生产环境禁止 http:// 源（含 localhost:3000 之类的历史开发值），
        # 否则 TLS 降级后的源仍可携带凭据发起跨域请求。
        if self.app_env.strip().lower() == "production":
            insecure = [origin for origin in origins if origin.lower().startswith("http://")]
            if insecure:
                raise ValueError(
                    "生产环境 CORS_ALLOWED_ORIGINS 不允许 http:// 源，"
                    "请改为 https:// 域名。检测到: " + ", ".join(insecure)
                )

    jwt_secret_key: str = ""
    jwt_algorithm: str = "HS256"
    # SEC-P2-001: RS256 非对称签名支持
    # HS256 (对称): jwt_secret_key 同时用于签名和验证 (开发环境默认)
    # RS256 (非对称): jwt_private_key 签名, jwt_public_key 验证 (生产环境推荐)
    # 切换方式: 设置 JWT_ALGORITHM=RS256 + JWT_PRIVATE_KEY_PATH + JWT_PUBLIC_KEY_PATH
    jwt_private_key_path: str = ""
    jwt_public_key_path: str = ""
    # 运行时加载的 PEM 内容 (由 security.py 在首次使用时从 path 加载)
    jwt_private_key_pem: str = ""
    jwt_public_key_pem: str = ""
    # SEC-P3-001: JWT issuer/audience 声明 (防止 token 跨服务重放)
    # 留空则不添加/不验证 iss/aud 声明 (向后兼容模式)
    jwt_issuer: str = ""
    jwt_audience: str = ""
    access_token_expire_minutes: int = 60
    # SEC-P2-003: 上传文件安全处理
    # EXIF 剥离: 用 Pillow 重编码图片, 删除 GPS/设备信息等敏感元数据
    enable_exif_strip: bool = True
    # ClamAV 病毒扫描: 对接 clamd 守护进程, 无连接时降级跳过
    enable_clamav_scan: bool = False  # 默认关闭, 需要 clamd 守护进程
    # AUDIT-2026-10-06 (P1-4): clamd 不可达 / 扫描异常时是否允许放行。
    # 默认 False = fail-closed：扫不出来就拒绝上传（病毒扫描不再是摆设）。
    # 仅在运维明确评估过风险（例如内网隔离环境）时才置 True。
    clamav_fail_open: bool = False
    clamav_host: str = "localhost"
    clamav_port: int = 3310
    clamav_unix_socket: str = ""  # 非空时优先使用 Unix socket
    # STAB-P2-009: OpenTelemetry 分布式追踪
    # 通过 OTLP 协议导出 trace 到外部 collector (如 Jaeger/Tempo/OTel Collector)
    otel_enabled: bool = False  # 默认关闭, 需要 opentelemetry-sdk + opentelemetry-exporter-otlp
    otlp_endpoint: str = ""  # OTLP collector 端点 (如 "http://localhost:4317")
    otlp_protocol: str = "grpc"  # "grpc" 或 "http/protobuf"
    otel_service_name: str = "mindcare-backend"
    otel_resource_attributes: str = ""  # 附加资源属性 (如 "key1=val1,key2=val2")
    refresh_token_expire_days: int = 7
    password_reset_token_expire_minutes: int = 30
    # 六位邮箱验证码有效期；验证码仅存 HMAC 摘要，过期即失效
    password_reset_code_expire_minutes: int = 10

    # S5：账号级登录失败限速（与 slowapi 的 IP 级限流互补）。
    # 生产/对外环境：窗口内失败达到 login_max_failures 后返回 429；
    # 本地开发/测试白名单环境自动放宽到 >=100，避免测试与 E2E 被误锁。
    login_max_failures: int = 10
    login_failure_window_seconds: int = 900

    # S5b：私有媒体短时签名 URL 有效期（秒）。
    # media_signing 会收敛到 30-3600 秒；签名 URL 仅供浏览器原生标签短期访问。
    media_url_ttl_seconds: int = 300

    # SEC-P1-002 修复：生产环境 (app_env=production) 必须配置 https:// 前缀
    # 默认值仅用于本地开发, 启动时由 apply_env_defaults 校验
    password_reset_base_url: str = "http://localhost:5173/reset-password"
    smtp_host: str = ""
    smtp_port: int = 587
    smtp_user: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = True
    smtp_from_email: str = ""

    model_dir: str = "models"

    # ISS-13 (B615): 固定从 HuggingFace Hub 下载的预训练模型 revision，防止供应链漂移。
    # 生产环境应固定为具体 commit hash（如 "a9050c1a"），而非浮动分支名。
    model_bert_revision: str = "main"

    enable_seed: bool = False

    # ── AUDIT-2026-09-28-P0-6: 生产环境限流是否强制要求 Redis 后端 ──
    # slowapi 在 Redis 不可用时会**静默降级**为进程内内存桶；多实例/多 worker 部署下
    # 每个实例独立计数，登录爆破等限流形同虚设。默认在生产环境 fail-fast（拒绝启动），
    # 让故障在部署期暴露，而不是在生产环境悄悄失去防护。
    # 仅在明确的计划内降级窗口（如 Redis 整体迁移且接受临时失效）才设为 False。
    rate_limit_require_redis: bool = True

    # ── AUDIT-2026-10-01 (P1-7) 修复：模型暂停开关（Kill Switch）的故障降级模式 ──
    # 与上面 rate_limit_require_redis 同属「Redis 不可用时该 fail-open 还是 fail-closed」问题。
    # Kill Switch 是事故响应开关：Redis 读不到权威状态时若按「未暂停」放行，
    # 多实例部署下「暂停模型预测」会静默失效 —— 这是本系统最不该 fail-open 的开关。
    #   "closed" ── 视为「已暂停」：预测端点返回 503，恢复操作同样被拒绝（无法确认即不放行）
    #   "open"   ── 按进程内内存状态放行（仅适用于单实例部署 / 无 Redis 的开发环境）
    #   留空 ""  ── 按 app_env 自动判定：production → closed；development/test → open
    # 默认留空：生产无需额外配置即获得 fail-closed；开发/测试不会被无 Redis 的常态打成 503。
    kill_switch_fail_mode: str = ""

    structured_model_mode: str = "primary"  # "primary" | "fallback"

    # ── S-02: 结构化预测默认模型版本 ──
    # "v1.23" (默认, 2026-09 金丝雀切换): Mendeley PHQ-9 真实数据训练的 external LR
    #   Pipeline, 真实场景 AUC 0.9131 / Brier 0.1152 (v1.20: AUC 0.8798 / Brier 0.1835)。
    #   特征契约: 12 个小写原始列, 缺失兜底见 feature_maps.DEFAULTS (训练集中位数)。
    # "v1.20" (回滚): 合成数据训练的 LogisticRegression, 历史稳定但存在过拟合。
    #
    # 回滚方式: 环境变量 STRUCTURED_DEFAULT_MODEL=v1.20 (无需改代码)。
    # 熔断兜底: STRUCTURED_MODEL_MODE=fallback 强制走规则回退 (与模型版本无关)。
    # 金丝雀观察: model_used 分布 (model_inference_total) + 监控分差
    #   (monitoring_score_deltas) + experimental_external_* 并行对比
    #   (structured_experimental_enabled=True 时 v1.20/v1.23 双路打分)。
    structured_default_model: str = "v1.23"  # "v1.20" | "v1.23"

    # ── 结构化预测实验性路径开关 ──
    # True (默认): 执行 3 路实验性推理, 提供对比数据
    # False: 跳过实验路径, 减少 CPU 放大 4 倍 (生产环境可选关闭)
    structured_experimental_enabled: bool = True

    # ── RES-P0-001 修复：ModelEngine 模型缓存 LRU 上限 ──
    # 防止 BERT+Keras 等大模型无界累积导致 OOM. 20 足够覆盖 PRELOAD_IDS(10) + 实验性模型
    # 0 表示禁用 LRU (仅用于测试, 生产环境不建议)
    model_cache_maxsize: int = 20

    # ── v1.25 路由配置 ──
    # ROUND_43：两项均已由代码读取（此前路由/短文本判定硬编码 0.80 / 20，
    # 改环境变量无效）；覆盖率达标走 structured，文本长度不足该值时降级。
    route_feature_coverage_threshold: float = 0.80
    route_lite_min_text_length: int = 20

    # ── 文本双语回退模型阈值 ──
    # 组级去泄漏评估 (scripts/modeling/v1_27/03_groupwise_leakage_free_eval.py)
    # 显示真口径最佳点约在 0.30 (Recall≈0.80 / Specificity≈0.73 / F1≈0.57);
    # 该阈值只作用于 text_improved_bilingual_model, 英文主模型保持默认 0.50。
    # ROUND_16 (P1-8)：默认值引用 SSOT 常量（口径单一事实源），环境变量仍可覆盖；
    # 一致性闸门 test_p2_40 TestThresholdSsot 钉死二者相等。
    text_bilingual_decision_threshold: float = TEXT_BILINGUAL_DECISION_THRESHOLD
    #: D2 双阈值门控上界：> 本值才直接判高风险；0.30–0.55 为疑似需复核区。
    text_bilingual_review_threshold: float = TEXT_BILINGUAL_REVIEW_THRESHOLD

    # ── v1.26 轻特征模型召回优化配置 ──
    lite_decision_threshold: float = 0.40
    # ── v1.27 lite LR 概率校准 ──
    # True: predict_lite 在 calibrator 产物存在时应用 Platt 校准, 并使用
    #       lite_calibrated_decision_threshold (校准空间重选阈值);
    #       产物缺失时自动回退 raw 概率 + lite_decision_threshold (行为不变)。
    # False: 完全禁用校准层 (回滚开关)。
    lite_calibration_enabled: bool = True
    lite_calibrated_decision_threshold: float = 0.40
    crisis_keywords: list[str] = [
        "想死",
        "自杀",
        "自残",
        "活不下去",
        "不想活",
        "结束生命",
        "死了算了",
        "一死了之",
        "不如死了",
        "死了一了百了",
    ]

    cors_allowed_origins: str = ""

    # P0-S2 修复：受信反向代理 IP / CIDR 列表（逗号分隔），仅这些来源的
    # X-Forwarded-For 头会被信任。生产环境应配置为 nginx/ALB 所在私网网段。
    trusted_proxies: str = ""
    # S5：显式声明位于反向代理之后；为 true 时生产启动强制校验 trusted_proxies 非空且合法
    behind_reverse_proxy: bool = False

    # PII 加密密钥 (v1.27): 用于敏感字段 (email/phone/emergency_contact) 加密
    pii_encryption_key: str = ""
    # P2-4: PII 密钥轮换 - 旧密钥列表 (逗号分隔, 仅用于解密回退)
    # 轮换流程: 将旧密钥加入此列表 → 新密钥设为 pii_encryption_key → 运行 scripts/rotate_pii_keys.py
    # 轮换完成后可清除此列表
    # SEC-C: 完整轮换 SOP 见 docs/ops/secrets-rotation-sop.md (4 类 Secrets 生命周期管理)
    pii_previous_keys: str = ""

    # ── RES-P0-002 修复：日志轮转配置 ──
    # 日志目录 (相对于 BACKEND_DIR, 默认 backend/logs/)
    log_dir: str = "logs"
    # 日志级别 (DEBUG/INFO/WARNING/ERROR/CRITICAL)
    log_level: str = "INFO"
    # 单个日志文件最大字节数 (默认 10MB), 超过后触发轮转
    log_max_bytes: int = 10 * 1024 * 1024
    # 保留的备份文件数 (超过后删除最旧的)
    log_backup_count: int = 5
    # 是否启用文件日志 (生产环境建议显式设为 true)
    log_to_file: bool = False
    # 是否启用控制台日志输出 (默认启用, 测试环境可关闭以减少噪音)
    log_console: bool = True

    # Sentry 配置
    sentry_dsn: str = ""
    sentry_environment: str = "development"
    sentry_traces_sample_rate: float = 0.1

    # ── v1.37 Grafana 仪表盘配置 ──
    # Grafana Service Account Token (用于 JSON Datasource 调用后端 /grafana/* 时的鉴权)
    # 留空 (None) 表示禁用 SA 鉴权路径, 仅允许 admin JWT 鉴权
    grafana_service_token: str | None = None

    # ── CRIT-006/007 修复：告警 Webhook 和 Metrics 端点鉴权 ──
    # AlertManager Webhook 共享密钥（留空时仅允许开发环境访问）
    alertmanager_webhook_secret: str = ""
    # Prometheus /metrics 端点访问令牌（留空时仅允许开发环境访问）
    metrics_access_token: str = ""

    # ── SEC-002/003 修复：Refresh Token httpOnly Cookie 配置 ──
    # 阶段1：后端双轨模式，同时支持 JSON body 和 Cookie 传递 refresh_token
    # Cookie 名称
    refresh_cookie_name: str = "refresh_token"
    # Cookie 路径（限制为 /api/v1/auth 以缩小范围）
    refresh_cookie_path: str = "/api/v1/auth"
    # 是否启用 Cookie 模式（开发环境可关闭以简化调试）
    refresh_cookie_enabled: bool = True

    # ── SEC-P1-005 修复：异常访问检测 ──
    # 周期扫描 OperationLog, 检测高频/非工作时间/异地/横向越权访问
    # 关联 alert_rules.py AR-303~AR-306 + tasks/anomaly_detection.py
    # 关联 metrics.py anomaly_access_detected_total / anomaly_access_last_detected_at
    anomaly_detection_enabled: bool = True
    # 高频访问检测: 同一用户 N 分钟内操作数超阈值
    anomaly_high_freq_window_minutes: int = 5
    anomaly_high_freq_threshold: int = 100
    # 非工作时间访问检测: 22:00~06:00 视为非工作时间 (UTC 小时)
    anomaly_off_hours_start: int = 22
    anomaly_off_hours_end: int = 6
    # 异地访问检测: 同一用户 N 小时内不同 IP 数量超阈值
    # 注: 当前无 GeoIP 解析, 简化为基于 IP 数量的检测
    anomaly_cross_region_window_hours: int = 24
    anomaly_cross_region_ip_threshold: int = 3
    # 横向越权访问检测: 同一用户 N 分钟内访问的不同 target_type 数量超阈值
    # 咨询师正常工作涉及多 target_type, 阈值按 operator_role 区分
    anomaly_lateral_window_minutes: int = 30
    anomaly_lateral_target_type_threshold: int = 5
    # 异常检测扫描间隔 (秒), Celery beat 调度使用
    anomaly_scan_interval_seconds: int = 300

    # ── ISS-112 修复：结构化评估是否启用 SHAP 特征解释 ──
    # SHAP explain_prediction 在请求路径耗时 200-500ms, 默认关闭,
    # 关闭时使用轻量启发式 risk_factors (不加载 SHAP 模型)
    risk_assessment_shap_explain_enabled: bool = False

    @property
    def cors_origins_list(self) -> list[str]:
        raw = self.cors_allowed_origins.strip()
        if not raw:
            # 未显式配置: 开发环境提供开发端口默认值；生产环境返回空列表（拒绝跨域）
            if self.app_env.strip().lower() == "production":
                return []
            return ["http://localhost:5173", "http://localhost:3000"]
        # M-Core-2 修复：通配符校验已移至 model_validator 启动时执行，
        # 此处仅做解析，避免每次请求重复校验。
        return [origin.strip() for origin in raw.split(",") if origin.strip()]

    @property
    def dev_credentials_allowed(self) -> bool:
        """凭据未配置时，是否允许回落到内置的「开发用默认值」。

        AUDIT-2026-10-06 (P1-3)：原判定写作 ``app_env == "production"`` 取反，
        于是 **staging / uat / "prod" / "Production "（带空格）等一切非严格
        production 的对外部署都会静默启用硬编码凭据** —— 谁都能用公开常量
        拉全量指标或注入伪造告警。

        改为**白名单制**：只有显式声明为本地开发/测试的环境才回落默认值，
        其余环境（含 staging/uat）一律 fail-closed，拒绝服务并要求运维显式配置。

        与 ``kill_switch_fail_closed`` 同一思路：判定只写一份，避免各调用点漂移。
        """
        return self.app_env.strip().lower() in _DEV_CREDENTIAL_ENVS

    @property
    def kill_switch_fail_closed(self) -> bool:
        """Kill Switch 在 Redis 不可用时是否 fail-closed（视为「已暂停」）。

        AUDIT-2026-10-01 (P1-7)：唯一的判定入口，避免 `kill_switch.py` 与
        其他地方各写一份 app_env 判断而漂移。判定顺序：
          显式配置 closed/open → 以配置为准；留空 → production 为 closed，其余为 open。
        """
        if self.kill_switch_fail_mode == "closed":
            return True
        if self.kill_switch_fail_mode == "open":
            return False
        return self.app_env.strip().lower() == "production"

    @property
    def SKLEARN_VERSION(self) -> str | None:
        """延迟首次访问时导入 sklearn 并缓存版本号。

        H-Core-5 修复：原实现为模块级普通函数，调用方写 settings.SKLEARN_VERSION
        (不带括号) 会得到函数对象而非版本字符串。改为 @property 符合 lazy property 语义。
        Windows 上导入 sklearn 可能触发 DLL 初始化崩溃，延迟到首次访问可避免模块加载阶段失败。
        """
        return _get_sklearn_version()


settings = Settings()

# OPT-P3-004：JWT 密钥安全校验唯一权威实现位于上方 Settings.apply_env_defaults
# model_validator：
# - 生产 + HS256 + 不安全密钥 → Settings() 构造即抛 ValueError，进程无法启动；
# - 开发 + 不安全密钥 → validator 内已自动生成随机密钥并告警。
# 因此此处原模块级的“生产 sys.exit(1)”与“开发 warnings.warn”两段检查均不可达
# （前者被 validator 抢先拦截，后者比较的是已再生成的密钥），为消除双份维护漂移
# 风险予以移除。修改密钥校验逻辑请仅改 model_validator。

# P1-INFRA-003/004 修复：生产环境强制要求 PII 加密密钥、Webhook 和 Metrics 鉴权令牌
if settings.app_env.strip().lower() == "production":
    _missing_prod_secrets: list[str] = []
    if not settings.pii_encryption_key:
        _missing_prod_secrets.append("PII_ENCRYPTION_KEY")
    if not settings.alertmanager_webhook_secret:
        _missing_prod_secrets.append("ALERTMANAGER_WEBHOOK_SECRET")
    if not settings.metrics_access_token:
        _missing_prod_secrets.append("METRICS_ACCESS_TOKEN")
    if _missing_prod_secrets:
        # P1-E 修复：使用 logger.critical 替代 print()，便于生产环境统一日志收集
        logger.critical(
            "以下密钥在生产环境未配置: %s。应用无法启动。请在 .env 文件中设置这些密钥。",
            ", ".join(_missing_prod_secrets),
        )
        sys.exit(1)


def __getattr__(name: str):
    """模块级懒加载属性 (PEP 562)。

    H-Core-5 修复：为 `from app.core.config import SKLEARN_VERSION` 提供向后兼容访问，
    返回版本字符串 (而非函数对象)，延迟首次访问时执行 sklearn 导入并缓存。
    """
    if name == "SKLEARN_VERSION":
        return _get_sklearn_version()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
