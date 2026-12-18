# 依赖项安全扫描 (SEC-A Dependency SCA)

> **关联任务**: SEC-A 依赖项 SCA 扫描
> **创建日期**: 2026-07-03
> **基线文档**: [SYSTEM_OPTIMIZATION_FOLLOWUP_PLAN.md](../archive/2026-09/SYSTEM_OPTIMIZATION_FOLLOWUP_PLAN.md)（已归档，仅供追溯）

---

## 1. 概述

本项目所有 Python 第三方依赖 (200+ 包) 必须通过 SCA (Software Composition Analysis) 扫描, 确保:
- 无 HIGH/CRITICAL 等级已知漏洞进入生产环境
- CI 每次构建自动扫描, 每周一定时全量复查
- 双重扫描 (pip-audit + safety) 交叉验证, 降低误报率

---

## 2. 工具选型

| 工具 | 数据源 | 用途 | 触发条件 |
|------|--------|------|---------|
| `pip-audit` | PyPI Advisory Database (官方) | 主扫描器, 阻塞合并 | PR / 每周一 |
| `safety` | Safety DB (商业数据库) | 交叉验证, 兜底 | PR / 每周一 |
| `npm audit` | npm 官方 Advisory (registry.npmjs.org) | 前端 `package-lock.json` 扫描, HIGH/CRITICAL 阻塞 | PR / 每周一 |
| `cyclonedx-py` + `npm sbom` | 本地锁定清单 | 产出 CycloneDX SBOM (Python / npm) | PR / 每周一 |

**选择理由**:
- `pip-audit` 由 PyPA (Python Packaging Authority) 维护, 数据源为 PyPI 官方 Advisory, 无商业授权风险
- `safety` 数据库与 pip-audit 互补, 部分 0-day 漏洞 safety 收录更快
- 两者均为 CLI 工具, 无需外部服务依赖, 适合 CI 集成
- 前端此前无任何 SCA 覆盖 (见 §5.1), R15 起由 `npm audit --package-lock-only` 补齐: 不装
  `node_modules`, 直接审计锁定树, 秒级完成

> **R15 口径说明 (2026-12)**: 本仓库的 `safety` 已从 `backend/requirements-dev.txt` 移除
> (根因: safety 3.8.1 钉死 `filelock<4.0`, 使审计树被迫落在带 13 个 CVE 的 filelock 3.32.7,
> 见 §9)。CI 的 `safety-scan` job 自行安装 safety, 不读该文件, 交叉验证能力不变。

---

## 3. CI 集成

### 3.1 主扫描 workflow

文件: [.github/workflows/dependency-scan.yml](../../.github/workflows/dependency-scan.yml)

触发条件:
- **Pull Request**: 以下任一路径变更时触发 — `backend/requirements.txt` /
  `backend/requirements-dev.txt` / `backend/requirements.lock` /
  `backend/requirements-dev.lock` / `frontend/package.json` /
  `frontend/package-lock.json` / 本 workflow 自身
- **定时**: 每周一 02:00 UTC (北京时间 10:00) 全量扫描所有依赖
- **手动**: 通过 GitHub Actions UI 触发 (workflow_dispatch)

扫描流程:
1. `pip-audit` 扫描 `requirements.txt` + `requirements-dev.txt`, 输出 JSON 报告 (`--strict`, 任何命中即失败)
2. `safety` 扫描 `requirements.lock` (部署实际安装的集合), 由 `scripts/safety_report_gate.py` 判定
3. `npm audit --package-lock-only --audit-level=high` 扫描 `frontend/package-lock.json`,
   HIGH/CRITICAL 阻塞, moderate 仅记录; JSON 报告作为 artifact 留证
4. `sbom` job 产出 CycloneDX SBOM (Python 生产集 + npm 全树) 并上传, 保留 90 天
5. 任一扫器失败使 CI 失败, 阻塞 PR 合并
6. 报告作为 artifact 上传, Python 报告保留 30 天

### 3.2 PR Quality Gates 集成

文件: [.github/workflows/pr-quality-gates.yml](../../.github/workflows/pr-quality-gates.yml)

新增 `dependency-scan` job:
- 仅在依赖文件变更时运行 (避免无依赖变更的 PR 浪费 CI 资源)
- `quality-gate-summary.needs` 加入 `dependency-scan`, 失败阻塞 PR 合并
- `skipped` 状态视为通过 (无依赖变更时)

---

## 4. 漏洞处理流程

### 4.1 漏洞分级

| 等级 | 处理时限 | 处理方式 |
|------|---------|---------|
| CRITICAL | 24 小时内 | 立即升级到修复版本; 无修复版本时紧急评估替代方案 |
| HIGH | 3 个工作日内 | 升级到修复版本; 评估影响范围 |
| MEDIUM | 1 个迭代内 | 记录到 [known-vulnerabilities.md](./known-vulnerabilities.md), 排期修复 |
| LOW | 持续跟踪 | 记录到 known-vulnerabilities.md, 随依赖升级修复 |

### 4.2 例外 (Ignore) 流程

当某漏洞无法立即修复时 (例如上游无修复版本), 可添加 `--ignore-vuln` 例外:

**步骤**:
1. 在 `docs/security/known-vulnerabilities.md` 中记录例外理由
2. 修改 `.github/workflows/dependency-scan.yml`, 添加 `--ignore-vuln <CVE-ID>` 参数
3. **必须**经安全负责人审批 (PR 评论中 @reviewer)
4. 设置例外有效期 (最长 90 天), 到期后必须重新评估

**例外条目必须包含**:
- CVE ID
- 受影响包与版本
- 例外理由 (上游无修复 / 影响范围有限 / 已通过 WAF 缓解 等)
- 例外有效期
- 审批人

---

## 5. 扫描覆盖面与 SBOM 闭环

### 5.1 覆盖面矩阵 (R15 盘点, 2026-12)

| 资产 | 清单文件 | 漏洞扫描 | SBOM | 说明 |
|------|---------|---------|------|------|
| 后端运行时 | `backend/requirements.lock` (125 钉位) | `safety` (lock) + `trivy` (镜像) | `sbom/backend-python.cdx.json` | 镜像按 lock 子集安装, trivy 再扫一遍已安装集合 |
| 后端顶层声明 | `backend/requirements.txt` / `requirements-dev.txt` | `pip-audit --strict` (现场解析) | — | 声明层漂移由 pip-audit 的现场解析暴露 |
| 后端开发工具链 | `backend/requirements-dev.lock` (114 钉位) | 本地 `pip-audit -r requirements-dev.lock --no-deps` (CI 未单列) | — | 见 §5.3 待办 |
| 前端依赖 | `frontend/package-lock.json` (866 组件) | `npm audit --package-lock-only` | `sbom/frontend-npm.cdx.json` | R15 新增; 此前完全无覆盖 |
| 容器镜像 | `backend/Dockerfile` / `frontend/Dockerfile` | `trivy` (`vuln` + `.trivyignore` 风险接受) | — | 镜像内 OS 包 + 语言包 |
| GitHub Actions | `.github/workflows/*.yml` | Dependabot (`github-actions` 生态) | — | R15 起全部 action 按 commit SHA 固定 |

### 5.2 SBOM (CycloneDX)

仓库内保留两份离线快照, 与 CI `sbom` job 同命令产生:

| 文件 | 格式 | 组件数 | 生成命令 (在仓库根执行) |
|------|------|--------|------------------------|
| `sbom/backend-python.cdx.json` | CycloneDX 1.6 | 125 | `cd backend && cyclonedx-py requirements requirements.lock --of json -o ../sbom/backend-python.cdx.json --output-reproducible` |
| `sbom/frontend-npm.cdx.json` | CycloneDX 1.5 | 866 | `cd frontend && npm sbom --sbom-format cyclonedx --package-lock-only --sbom-type application > ../sbom/frontend-npm.cdx.json` |

纪律:
- Python SBOM 加 `--output-reproducible` (无时间戳/随机 serial), 可逐字节比对;
  npm 的 `npm sbom` 输出含 `timestamp` 与 `serialNumber`, 只能按「组件数 + 组件清单」比对,
  不可直接 `git diff` 判定新鲜度。
- SBOM 是**某一时点的证据**, 不具备门禁能力: 门禁仍是 §3.1 的三个扫描 job。
  CI 每次运行重新生成并保留 90 天, 用于按发布批次对账。
- 依赖清单变更后必须同步刷新快照, 否则快照与 lock 不一致 (见 §9 的变更记录)。

### 5.3 闭环缺口 (如实记录, 未闭环项)

1. **GitHub Dependabot / 安全告警 API 在本环境不可达**: 该接口需要仓库管理员级
   token 才能读取 `/repos/{owner}/{repo}/dependabot/alerts` 与 `code-scanning/alerts`,
   本次交付只使用了一次性推送 token (只具备 `contents: write` 的 push 用途),
   因此**没有**任何来自 GitHub 安全告警面板的真实数据。本文档与 §9 的所有漏洞计数
   均来自本地 `pip-audit` (PyPI Advisory) 与 `npm audit` (npm Advisory) 的实跑输出,
   不含编造或推算值。
2. **`requirements-dev.lock` 未纳入 CI 门禁**: CI 的 `pip-audit` job 扫的是两份 `.txt`
   的现场解析树, 不扫 dev lock。R15 的 dev lock 是本地修复并实测零漏洞
   (`pip-audit -r requirements-dev.lock --no-deps`), 若要变成持续门禁需在 workflow 中
   增加一条 lock 扫描命令; 因该命令在 CI 上需额外索引访问, 本次未擅自加门禁, 列入待办。
3. **前端 `moderate` 级 6 条未处置**: 见 §9.3, 修复方式只能是 `@vue/test-utils` 降级
   (2.5.x → 2.4.11, semver major 回退) 或对 `glob`/`minimatch` 打 overrides, 两者都会
   改动测试链实际版本, 无法在本次「不改业务功能」范围内验证, 故仅记录不修。
4. **`requirements.in` / `requirements-dev.in` 与 `.txt` 仍不同步**: 两个 `.in` 无运行期
   消费者, 只被 `tests/test_sec_p2_003_stab_p2_009_sec_p2_005.py` 的 10 个用例保护,
   且与同名 `.txt` 构成 Dependabot 的「源→产物」配对 (会把 `.txt` 整段重写)。
   改动它需同步改上述门禁测试与 Dependabot 既有结论, 属架构改动, 见 §9.4。

---

## 6. 已知漏洞跟踪

文件: [known-vulnerabilities.md](./known-vulnerabilities.md)

记录所有未修复的 MEDIUM/LOW 漏洞与例外条目, 包含:
- CVE ID / GHSA ID
- 受影响包与版本
- 漏洞描述
- 影响评估 (是否可利用 / 影响范围)
- 处理状态 (待修复 / 已例外 / 已修复)
- 跟踪链接 (上游 issue / PR)

---

## 7. 验收清单

- [x] `pip-audit` 在 CI 中成功运行, 输出 JSON 报告
- [x] `safety` 作为交叉验证扫描器运行
- [x] HIGH/CRITICAL 漏洞阻塞 PR 合并 (通过 `--strict` 标志)
- [x] 每周一定时全量扫描, 报告归档 30 天 (artifact retention-days=30)
- [x] 文档说明扫描策略与例外流程 (本文档)
- [x] `backend/requirements-dev.txt` 添加 `pip-audit>=2.7.0` 与 `safety>=3.2.0`
- [x] R15: 前端 `package-lock.json` 纳入扫描 (`npm-audit` job)
- [x] R15: 产出 Python + npm CycloneDX SBOM (仓库快照 + CI artifact 90 天)
- [x] R15: 全部 `.github/workflows` 的 action 按 commit SHA 固定, workflow 级最小权限齐备
- [ ] R15 待办: `requirements-dev.lock` 纳入 CI 门禁 (见 §5.3 第 2 条)
- [ ] R15 待办: 前端 6 条 moderate 处置 (见 §9.3)

---

## 8. 相关命令 (本地运行)

```bash
# 本地运行 pip-audit (推荐提交前自检)
cd backend
pip-audit --requirement requirements.txt --requirement requirements-dev.txt

# 输出 JSON 报告
pip-audit --requirement requirements.txt --format json --output report.json

# 跳过特定 CVE (与 CI 配置一致)
pip-audit --requirement requirements.txt --ignore-vuln CVE-XXXX-XXXXX

# safety 扫描
safety scan --file requirements.txt --output json

# R15: 锁文件精确审计 (不解析依赖树, 只按钉位查公告; 这是判定 lock 是否干净的权威口径)
pip-audit -r requirements.lock --no-deps
pip-audit -r requirements-dev.lock --no-deps

# R15: 声明 -> lock 的一致性重编译对账 (有差异说明 lock 陈旧, 需重生成)
uv pip compile requirements.txt -o /tmp/requirements.lock.check --python-version 3.11
diff requirements.lock /tmp/requirements.lock.check

# R15: 前端扫描 + SBOM
cd ../frontend
npm audit --package-lock-only --audit-level=high --registry=https://registry.npmjs.org
npm sbom --sbom-format cyclonedx --package-lock-only --sbom-type application \
  > ../sbom/frontend-npm.cdx.json
```

> 注意: `frontend/.npmrc` 指向 `registry.npmmirror.com`, 该镜像未实现
> `/-/npm/v1/security/audits`, 直接 `npm audit` 会报 `audit endpoint returned an error`;
> 必须显式 `--registry=https://registry.npmjs.org`。

---

## 9. R15 依赖清单基线与变更记录 (2026-12-18)

基线: `feat/m1-integration @ 200692e`, 工作分支 `r15/supply-chain`。
本节数字全部来自本机实跑 (命令见 §8), 未使用 GitHub 安全告警接口数据 (见 §5.3 第 1 条)。

### 9.1 盘点结果

| 检查项 | 结论 |
|--------|------|
| `requirements.txt` → `requirements.lock` | 一致: 38 条声明全部被 125 个钉位满足 |
| `requirements-dev.txt` → `requirements-dev.lock` (修复前) | **不一致**: `pytest-xdist` 缺失; lock 残留已从 `.txt` 移除的 `safety==3.8.1` 及其 25 个传递依赖 |
| `requirements-dev.lock` (修复前) 可安装性 | **不可安装**: 含 Windows 专属 `pywin32==312`, Linux 解析直接 unsatisfiable |
| `requirements-dev.lock` (修复前) 漏洞 | **55 条公告**: `filelock 3.32.7` 40 条 (`CVE-2026-1129xx` 13 + `CVE-2026-144xxx` 27)、`pypdf 6.21.1` 10、`brotli 1.2.0` 2、`certifi 2026.7.22` 2、`black 26.10.0` 1（单次同口径读数, 见 §9.4） |
| `requirements.lock` 漏洞 | 0 (`pip-audit -r requirements.lock --no-deps`) |
| 模型钉版 | lock 已为 `scikit-learn==1.8.0` / `joblib==1.5.3` / `torch==2.14.1` / `tensorflow==2.21.0` / `transformers==5.18.0`; 修复前 `.txt` 只钉了前两个, 后三个仅写下限 (本轮已改为硬钉, 版本未变) |
| `package.json` ↔ `package-lock.json` | 一致: 13 生产 + 25 开发依赖的声明区间与 lock 根节点逐一相同, `npm ls --package-lock-only` 无 missing/invalid |
| 前端漏洞 | 6 条 moderate / 0 high / 0 critical (全部落在 `@vue/test-utils` → `js-beautify` → `glob`/`minimatch`/`editorconfig` 与 `workbox-build` → `glob` 的开发链) |
| Actions 固定 | 5 个 `actions/*` 官方 action 使用可变 tag, 其余 5 个第三方/`github/*` 已钉 SHA; `container-scan.yml` 缺 workflow 级默认权限 |

### 9.2 本次变更 (全部可验证)

1. `backend/requirements-dev.lock` 重生成:
   - 移除 `safety` 及其依赖树 25 个包 (`safety` / `safety-schemas` / `dparse` / `nltk` /
     `flask*` / `pywin32` / `tqdm` / `typer` / `authlib` / `joblib 1.6.0` 等),
     与 `requirements-dev.txt` 的既有决策对齐;
   - 补入 `pytest-xdist==3.9.0` 与 `execnet==2.1.2` (`.txt` 已声明, lock 缺失);
   - 安全补丁级升级: `filelock 3.32.7 → 4.6.2` (40 条公告)、
     `certifi 2026.7.22 → 2026.11.20`、`pypdf 6.21.1 → 6.21.4` (10 条)、
     `black 26.10.0 → 26.12.0`、`brotli 1.2.0 → 1.2.1`;
   - 其余 107 个钉位逐条未变 (重编译用 `uv pip compile` 的「优先沿用既有钉位」语义校验)。
2. `backend/requirements.txt`: `torch` / `tensorflow` / `transformers` 由下限改为
   与 lock 相同的硬钉 (版本未升级); 补声明 `pillow>=10.0.0,<14.0.0`
   (`file_security_service.py` 运行期直接 `from PIL import Image`)。
3. `backend/requirements-dev.txt`: 补声明 `pyyaml>=6.0,<7.0` (6 个测试直接 `import yaml`)。
4. `.github/workflows/*.yml` (13 个文件): `actions/checkout` / `setup-python` /
   `setup-node` / `upload-artifact` / `download-artifact` 共 57 处由可变 tag 改为
   commit SHA + 版本注释 (改造前 67 处 `uses` 中仅 10 处已钉 SHA; 改造后 74 处全部为
   SHA, 含本次新增的 6 处); `container-scan.yml` 补 workflow 级
   `permissions: contents: read`; `github/codeql-action/upload-sarif` 的版本注释由
   不可回溯的 `# v4` 修正为可核对的 `# v4.38.3`。
   全部 10 个 action 的 SHA 均用 `git ls-remote` 逐 tag 复核一致。
5. `dependency-scan.yml`: 新增 `npm-audit` job、`sbom` job; 触发路径补
   `requirements-dev.lock` 与前端两件套; `notify-failure` 纳入 `npm-audit`。
6. `sbom/backend-python.cdx.json` (125 组件) 与 `sbom/frontend-npm.cdx.json` (866 组件) 入库。

### 9.3 未处置项

| 项 | 原因 | 依据 |
|----|------|------|
| 前端 6 条 moderate (`@vue/test-utils` 链、`workbox-build`→`glob`) | 唯一「修复」是把 `@vue/test-utils` 从 2.5.x 降到 2.4.11 (semver 主版本回退) 或对 `glob`/`minimatch` 打 overrides; 两者都会改变测试链实际版本, 需安装 `node_modules` 并跑全套 vitest/playwright 才能验证, 超出「不改业务功能 + 只做可验证补丁」范围 | `npm audit --json` 的 `fixAvailable` 字段 |
| `requirements.in` / `requirements-dev.in` 与 `.txt` 不同步 | 无运行期消费者, 但与同名 `.txt` 构成 Dependabot「源→产物」配对; 改动需同步修改 10 个门禁用例与 Dependabot 既有结论 | `backend/tests/test_sec_p2_003_stab_p2_009_sec_p2_005.py` |
| `requirements-dev.lock` 未进 CI 门禁 | 需在 workflow 中新增 lock 精确审计命令与索引配置, 属新增门禁而非修复 | §5.3 第 2 条 |
| `requirements.lock` 重编译会产生 `nvidia-*` / `triton` / `uvloop` 等平台相关新增项 | 本环境重编译 `requirements.txt` 时, `torch==2.14.1` 的 Linux 平台依赖被解析出来; 现有 lock 无这些条目 (历史编译环境差异), 差异与本次钉版无因果关系, 未擅自把 20 个 CUDA 包写入生产 lock | 本地 `uv pip compile` 对账输出 |

### 9.4 复现与验证记录

| 验证 | 命令 | 结果 |
|------|------|------|
| 声明/钉位一致性 | 用 `packaging.requirements` 逐条比对 `.txt` 声明区间与 lock 钉位 (脚本见本节说明) | 两份 `.txt` 与各自 lock「一致」 |
| 生产集漏洞 | `pip-audit -r requirements.lock --no-deps` | No known vulnerabilities found |
| 开发集漏洞 | `pip-audit -r requirements-dev.lock --no-deps` | No known vulnerabilities found (修复前按同口径单次快照为 55 条) |
| 开发集可安装性 | `uv pip install --dry-run -r requirements-dev.lock` | 114 包全部可解析 (修复前 `pywin32==312` 直接失败) |
| 前端漏洞 | `npm audit --package-lock-only --registry=https://registry.npmjs.org` | 6 moderate, 0 high, 0 critical (与修复前同, 未改动前端依赖) |
| 前端依赖树 | `npm ls --all --package-lock-only` | 无 missing / invalid (仅 optional 未满足, 属正常) |
| SBOM 形状 | 解析两份 `sbom/*.cdx.json` | `bomFormat=CycloneDX`, 125 / 866 组件 |
| Workflow 语法 | `yaml.safe_load` 全部 13 个文件 | 全部可解析, 均有 workflow 级 `permissions` |
| Action SHA 可回溯 | `git ls-remote <repo> refs/tags/<tag> refs/tags/<tag>^{}` 逐个比对 | 10 个 action / 74 处引用全部一致 |
| 依赖清单门禁测试 | `pytest tests/test_sec_p2_003_stab_p2_009_sec_p2_005.py -k Requirements --noconftest -o addopts=` | 15 passed, 44 deselected |

> 一致性检查的口径 (可独立复现): 逐行读取 `.txt`, 用 `packaging.requirements.Requirement`
> 解析出 `Requirement.specifier`, 再在 `.lock` 中取同名的 `==` 钉位, 断言
> `specifier.contains(Version(pin))`。任何 `NOT-IN-LOCK` 或越界即为漂移。
> 「修复前 55 条公告」的读数方式: 原 dev lock 因 `pywin32` 无法在 Linux 安装, 故把 5 个
> 问题包按原版本 (`filelock==3.32.7` / `pypdf==6.21.1` / `brotli==1.2.0` /
> `certifi==2026.7.22` / `black==26.10.0`) 写成一份 requirements 单次审计取总和 ——
> 同一公告库、同一命令, 避免跨时点计数漂移。

---

## 10. 变更日志

| 日期 | 变更内容 | 作者 |
|------|---------|------|
| 2026-07-03 | 初始版本, 创建 SEC-A SCA 扫描文档 | 系统优化团队 |
| 2026-12-18 | R15: 补前端 `npm audit` + SBOM 闭环、lock 重生成与补丁级安全修复、action SHA 固定与最小权限、盘点/待办如实记录 | 后端开发工程师 |
