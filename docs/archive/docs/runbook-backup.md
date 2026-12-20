# Pivot2 运维与备份手册（Runbook）

## 1. 开发库与生产库隔离

- 开发期使用独立 PostgreSQL 实例或库 `pivot2_dev`（绝不连接旧仓库库）。
- `pgserver` 本地测试运行时通过 `XDG_RUNTIME_DIR` 隔离，单测为每个用例建临时独立库并执行 `alembic upgrade head`。

## 2. 备份与恢复（pg_dump / pg_restore）

```bash
# 全库自定义格式备份
pg_dump -h 127.0.0.1 -p 5432 -U postgres -Fc -f "pivot2_$(date +%Y%m%d_%H%M%S).dump" pivot2_dev

# 恢复到新库验证
createdb -h 127.0.0.1 -p 5432 -U postgres pivot2_restore_check
pg_restore -h 127.0.0.1 -p 5432 -U postgres -d pivot2_restore_check --no-owner pivot2_YYYYMMDD_HHMMSS.dump
```

## 3. 数据库最小权限角色（G1b）

```sql
-- 仅 pivot_ledger 角色持有 tasks UPDATE 与 events INSERT 权限
CREATE ROLE pivot_ledger_role LOGIN PASSWORD '...';
CREATE ROLE pivot_readonly_role LOGIN PASSWORD '...';

REVOKE ALL ON ALL TABLES IN SCHEMA public FROM PUBLIC;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO pivot_ledger_role;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO pivot_readonly_role;
```

## 4. 旧库只读角色创建（仅 T6 切流迁移时按需使用）

```sql
CREATE ROLE pivot_migration_ro LOGIN PASSWORD '...' NOINHERIT;
GRANT CONNECT ON DATABASE postgres TO pivot_migration_ro;
GRANT USAGE ON SCHEMA public TO pivot_migration_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO pivot_migration_ro;
```

## 5. 端口与进程分工

- 旧系统默认端口：`127.0.0.1:8421`（开发期间禁止触碰，由 `/usr/local/bin/pivotctl` 与 `/etc/nginx/dsh-gateway/34-pivot-frontend.inc` 托管）。
- 新系统开发端口：`127.0.0.1:8441`。
- T6 切流（需用户明确许可）：经 `pivotctl` 将新服务切至 `8421`、旧服务挪至 `8425` 排空，nginx `/pivot/api/v1/user/* -> 127.0.0.1:8421` 保持不变；回滚只需将端口换回。
