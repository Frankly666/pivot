---
name: docker-compose-audit
description: 审计 Dockerfile 与 docker-compose 安全加固、镜像瘦身与资源限制
---
# Docker / Compose 审计清单

1. 检查基础镜像是否固定版本或 digest，避免 `:latest` 漂移。
2. 核查是否使用多阶段构建、`.dockerignore` 与非 root 运行用户（`USER`）。
3. 检查端口绑定（避免误把数据库/内部端口暴露到 `0.0.0.0`）、敏感环境变量与挂载权限。
4. 核对 `healthcheck`、`restart` 策略与内存/CPU 限制配置。
5. 输出「高/中/低风险 → 最小修改 diff → 复核命令」。
