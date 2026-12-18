# 已知漏洞跟踪 (Known Vulnerabilities)

> **关联任务**: SEC-A 依赖项 SCA 扫描
> **创建日期**: 2026-07-03
> **维护说明**: 本文档记录所有未修复的 MEDIUM/LOW 漏洞与已审批的 `--ignore-vuln` 例外条目
> **更新频率**: 每周一定时扫描后更新; CRITICAL/HIGH 漏洞立即更新

---

## 1. 活跃漏洞 (待修复)

> 等级: MEDIUM / LOW (CRITICAL/HIGH 必须在 24h~3 工作日内修复, 不在此记录)

| CVE ID | 受影响包 | 当前版本 | 修复版本 | 等级 | 影响评估 | 处理状态 | 跟踪链接 | 备注 |
|--------|---------|---------|---------|------|---------|---------|---------|------|
| GHSA-3g3m-2fjr-6pw4 | glob (npm, dev 链) | 13.x（经 `@vue/test-utils`→`js-beautify` / `workbox-build`） | 无同链修复版本 | moderate | 仅构建/测试期可达; 不接受外部 glob pattern, 无运行期暴露面 | 待办（需改测试链版本才能消） | https://github.com/advisories/GHSA-3g3m-2fjr-6pw4 | R15 记录, 见 dependency-scan.md §9.3 |
| GHSA-qxr8-q827-836c | glob (npm, dev 链) | 同上 | 同上 | moderate | 同上 | 待办 | https://github.com/advisories/GHSA-qxr8-q827-836c | 同上 |
| GHSA-c6wh-w8c3-cv3g | glob (npm, dev 链) | 同上 | 同上 | moderate | 同上 | 待办 | https://github.com/advisories/GHSA-c6wh-w8c3-cv3g | 同上 |
| GHSA-g3hv-75wg-m249 | minimatch (npm, dev 链) | 11.x | 11.0.8+（受父包约束够不着） | moderate | ReDoS; 输入来自仓库内配置文件, 非用户输入 | 待办 | https://github.com/advisories/GHSA-g3hv-75wg-m249 | 同上 |
| GHSA-c859-jr93-m5j4 | minimatch (npm, dev 链) | 同上 | 同上 | moderate | `escape()` 语义偏差, 非安全边界 | 待办 | https://github.com/advisories/GHSA-c859-jr93-m5j4 | 同上 |
| editorconfig / js-beautify | editorconfig 1.0.3–3.0.2 / js-beautify >=1.14.9 | 随 `@vue/test-utils` | 需降级 `@vue/test-utils` 至 2.4.11 | moderate | 均为上表 glob/minimatch 的传播节点, 本身无独立已披露漏洞 | 待办 | `npm audit --json` 的 `via` 字段 | 同上 |

> 说明: 上表 6 条全部来自 `npm audit --package-lock-only` 实跑结果, 均为开发依赖链,
> 生产构建产物不包含这些包。处置门槛是 HIGH/CRITICAL（阻塞）; moderate 按 §1 约定
> 记录并排期, 处置方案与阻塞原因见 [dependency-scan.md §9.3](./dependency-scan.md)。

---

## 2. 已审批例外 (--ignore-vuln)

> 每条例外必须包含: CVE ID / 受影响包 / 例外理由 / 有效期 / 审批人
> 例外有效期最长 90 天, 到期后必须重新评估

| CVE ID | 受影响包 | 版本 | 例外理由 | 有效期 | 审批人 | 添加日期 | CI 中的忽略参数 |
|--------|---------|------|---------|--------|--------|---------|---------------|
| _(空)_ | _(无已审批例外)_ | | | | | | |

### 例外示例 (模板, 实际条目需替换)

```
| CVE-2024-XXXXX | example-pkg | 1.2.3 | 上游 v2.0 修复, 但 v2.0 有 breaking change 需评估 | 2026-09-30 | @security-lead | 2026-07-03 | --ignore-vuln CVE-2024-XXXXX |
```

---

## 3. 已修复漏洞 (历史记录)

> 保留最近 6 个月的修复记录, 用于审计与回归

| CVE ID | 受影响包 | 修复版本 | 修复日期 | 修复 PR | 备注 |
|--------|---------|---------|---------|---------|------|
| CVE-2026-1129xx（13 条）+ CVE-2026-144xxx（27 条） | filelock | 3.32.7 → 4.6.2 | 2026-12-18 | r15/supply-chain | `requirements-dev.lock` 重生成; 根因是 safety 3.8.1 钉死 `filelock<4.0`, 移除 safety 后自然解除（公告数由 `pip-audit -r <filelock 单包>` 实测 40 条） |
| PYSEC-2026-4320（2 条） | certifi | 2026.7.22 → 2026.11.20 | 2026-12-18 | r15/supply-chain | dev lock 补丁级升级, 与生产 lock (2026.11.20) 对齐 |
| CVE-2026-115572/115580/115585/119203–119209（10 条） | pypdf | 6.21.1 → 6.21.4 | 2026-12-18 | r15/supply-chain | 声明区间 `>=5.0,<7` 内的补丁级修复 |
| CVE-2026-114134 | black | 26.10.0 → 26.12.0 | 2026-12-18 | r15/supply-chain | dev 工具链 |
| PYSEC-2026-4322（2 条） | brotli | 1.2.0 → 1.2.1 | 2026-12-18 | r15/supply-chain | 传递依赖 (mkdocs 链) |
| PYSEC-2026-3740 | nltk | 随 safety 一并移除 | 2026-12-18 | r15/supply-chain | 此前是唯一豁免项（上游无修复版），移除 safety 后该包不再出现在 dev lock |

---

## 4. 扫描基线快照

> 每周一定时扫描后, 在此记录基线状态

| 扫描日期 | pip-audit 结果 | safety 结果 | 总漏洞数 | CRITICAL | HIGH | MEDIUM | LOW | 报告链接 |
|---------|---------------|------------|---------|----------|------|--------|-----|---------|
| 2026-12-18 (R15) | `requirements.lock`: 0 条; `requirements-dev.lock`: 0 条（修复前 55 条公告 / 5 个包） | 未在本环境执行（需 CI 内 `SAFETY_API_KEY`, 本环境无该 secret） | Python 0 / npm 6 | 0 | 0 | 6（全为 npm dev 链） | 0 | 见 [dependency-scan.md §9.4](./dependency-scan.md) |

> 口径: 上表 Python 读数来自 `pip-audit -r <lock> --no-deps` 实跑; npm 读数来自
> `npm audit --package-lock-only --registry=https://registry.npmjs.org` 实跑。
> **GitHub Dependabot / code-scanning 告警接口在本环境不可达**, 故本表不含任何来自
> GitHub 安全面板的数据（说明见 [dependency-scan.md §5.3](./dependency-scan.md)）。

---

## 5. 变更日志

| 日期 | 变更内容 | 作者 |
|------|---------|------|
| 2026-07-03 | 初始版本, 创建已知漏洞跟踪文档 | 系统优化团队 |
| 2026-12-18 | R15: 首次填入真实读数 —— dev lock 13 条清零 (6 类包)、npm 6 条 moderate 入表、基线快照与 GitHub 告警接口不可达说明 | 后端开发工程师 |
