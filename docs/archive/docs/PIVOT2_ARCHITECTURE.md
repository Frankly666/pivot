# Pivot2 架构地图

## 请求与状态路径

```text
浏览器
  └─ frontend/src/features/shell/AppShell.tsx
      ├─ KernelTransport → /api/v1/user/*
      ├─ EventSource → EventBus 的六类 SSE
      └─ registry/screens.ts → 懒加载页面
          └─ MissionControlStage → OrcaChatHost / TaskPanel / TaskFlow

FastAPI
  ├─ pivot_app/api/user.py       用户会话、任务、报告和附件
  ├─ pivot_app/api/worker.py     Worker 领取、事件和 artifact 上传
  ├─ pivot_app/runner.py         主脑回合与协调
  └─ pivot_app/main.py           组合根、认证边界、发布围栏

账本
  ├─ pivot_ledger/api.py         事务、租约、fencing、幂等
  ├─ pivot_ledger/guard.py       Worker 事件状态机与证据门禁
  ├─ pivot_ledger/views.py       任务、事件和 Worker 只读投影
  └─ PostgreSQL                  任务、消息、作业、事件、gate

Worker
  └─ pivot_worker/*              领取作业、执行器、终端、报告上传和回执

持久文件
  ├─ PIVOT_ARTIFACTS_DIR         内容摘要命名的 artifact
  └─ PIVOT_ATTACHMENTS_DIR       私有消息附件
```

## 关键不变量

- 任务状态来自账本，连接失败只影响读取状态，不伪造任务结论。
- Worker 回执必须通过租约、fencing、artifact 登记和摘要校验后才能完成作业。
- 报告下载同时校验会话授权、任务引用、摘要格式和配置的 artifact 根目录。
- 工作区写入任务携带不可变 repository pin，续作只能继承父任务已冻结的 pin。
- 正式更新只切换不可变槽，`deploy/production.py` 负责围栏、健康检查和回滚。
