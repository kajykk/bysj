# 旧迁移链归档（legacy_versions）

本目录是 **R10 之前的全部 22 条 Alembic 迁移**的只读归档，用于：

1. 追溯历史 schema 演进（每条迁移的 DDL 仍可逐条阅读）；
2. 记录「旧 head → 新基线」映射，供旧库 stamp 与问题排查。

## 硬约束

- **不参与 Alembic 运行**：`backend/alembic.ini` 的 `script_location = alembic`
  只扫描 `alembic/versions/`；本目录**没有**、也**不得**加入 `version_locations`。
  否则旧链会与新基线形成两个 base，`alembic upgrade head` 直接报多 head。
- **只读**：不得修改文件内容、不得在此目录新增迁移。新 schema 变更一律写在
  `alembic/versions/` 下的新迁移里。
- 目录内文件仍会被测试/审计脚本按**历史证据**读取（例如
  `test_perf_p2_002_is_latest.py` 校验 `j1f6a7b8c9d0` 的回填 UPDATE），
  因此不要删除文件。

## 旧 head → 新基线映射

| 项目 | 值 |
|---|---|
| 旧 head（迁移链末端 revision） | `s3b4c5d6e7f8` |
| 新基线 revision | `0001_baseline_schema` |
| 映射动作 | `python scripts/stamp_baseline.py`（先 `--dry-run` 校验，再正式执行） |
| 语义 | 仅改写 `alembic_version.version_num`，**不执行任何 DDL、不改业务数据** |

旧库（`alembic_version.version_num = 's3b4c5d6e7f8'`）在 stamp 之前，
**任何** alembic 命令都会失败并提示
`Can't locate revision identified by 's3b4c5d6e7f8'` —— 这是预期行为，
因为旧 revision 已不在 version_locations 中。

## 为什么旧库不能「重放旧链」自证

旧链在空库上是断的：第 1 条 `eab25055097a`（consolidated_initial_schema）
的 `upgrade()` 只有 `pass`；第 2 条 `5f2c9d3a1b7e` 立即引用 `users` 表外键，
空库执行必然 `relation "users" does not exist`。

因此线上旧库的真实形态只能是：`Base.metadata.create_all()` 建表 +
`alembic stamp head` 写版本号。`stamp_baseline.py` 正是为这种库设计的：
它把「库结构」与「新基线期望结构」逐表逐列比对，一致才允许 stamp。

## 22 条迁移清单（按 revision 字典序）

| revision | down_revision | 说明 |
|---|---|---|
| `eab25055097a` | `None` | consolidated_initial_schema（空实现，历史基线占位） |
| `5f2c9d3a1b7e` | `eab25055097a` | add_refresh_token_sessions |
| `b1a7c0d9f4e8` | `5f2c9d3a1b7e` | add_schema_model_constraints |
| `c3d8e5f6a9b2` | `5f2c9d3a1b7e` | add_monitoring_log_table |
| `d4e9f7a8c3b1` | `c3d8e5f6a9b2` | add_canary_record_table |
| `e5f0a8b9d4c2` | `d4e9f7a8c3b1` | add_validation_result_table |
| `f6a1b9c0e5d3` | `e5f0a8b9d4c2` | add_drift_alert_table |
| `a1b2c3d4e5f6` | `f6a1b9c0e5d3` | add_review_and_crisis_tables |
| `6e25d8827741` | (`a1b2c3d4e5f6`, `b1a7c0d9f4e8`) | merge dual heads v1.20 |
| `a7b8c9d0e1f2` | `6e25d8827741` | add_oplog_composite_indexes_v1_36 |
| `f7b2c3d4e5f6` | `a7b8c9d0e1f2` | fix_crisis_event_indexes_and_fk_ondelete |
| `b8c9d0e1f2a3` | `a7b8c9d0e1f2` | add_p1d_indexes_and_constraints |
| `g8c3d4e5f6a7` | `f7b2c3d4e5f6` | add_orm_constraints_p1d8 |
| `h9d4e5f6a7b8` | (`g8c3d4e5f6a7`, `b8c9d0e1f2a3`) | add_pii_encryption_email_hash |
| `i0e5f6a7b8c9` | `h9d4e5f6a7b8` | add_am_silence_id_column |
| `j1f6a7b8c9d0` | `i0e5f6a7b8c9` | add_risk_assessment_is_latest |
| `k2a7b8c9d0e1` | `j1f6a7b8c9d0` | add_canary_route_prefix |
| `l3c5d7e9f0a1` | `k2a7b8c9d0e1` | add_super_admin_role |
| `m1a2b3c4d5e6` | `l3c5d7e9f0a1` | add_is_latest_partial_unique_constraints |
| `n2b3c4d5e6f7` | `m1a2b3c4d5e6` | add_canary_single_running_unique_index |
| `r2a3b4c5d6e7` | `n2b3c4d5e6f7` | add_intervention_active_per_user_unique_index |
| `s3b4c5d6e7f8` | `r2a3b4c5d6e7` | add_user_password_lifecycle_fields（**旧 head**） |

## 旧库操作顺序（摘要）

```bash
pg_dump -Fc "$DATABASE_URL" > backup_before_stamp.dump   # 1. 先备份
python scripts/stamp_baseline.py --dry-run               # 2. 只读比对，输出差异
python scripts/stamp_baseline.py                         # 3. 比对通过后 stamp
alembic current                                          # 4. 应显示 0001_baseline_schema (head)
alembic check                                            # 5. 应无新增 upgrade 操作
```

详见 `docs/DEPLOYMENT_GUIDE.md` 的「数据库迁移」章节。
