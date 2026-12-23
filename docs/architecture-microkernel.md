# Pivot2 Microkernel & Pluggable Extension Architecture

> Branch baseline: `feat/kernel-foundation-m1`
> Core principle: **Tiny frozen ACID ledger + zero-dependency microkernel host + declarative cross-platform deployment**. Adding new business capabilities requires **zero kernel edits**.

## 1. Layered Architecture Overview

```mermaid
flowchart TB
  subgraph UI["Frontend Shell (frontend/src/registry)"]
    SlotReg["UI Slot Registry\nrail | screen | settings | renderer | statusBar | cardActions\nregisterPluginBundle() + useViews()"]
  end

  subgraph Edge["Edge / CVM Gateway (pivot_cloud)"]
    GW["Gateway\nRestricted Public Cloud (default)\nOwner Full Workbench (owner_workbench=True)"]
  end

  subgraph Kernel["Microkernel Host (pivot_app/host.py)"]
    Host["PluginHost\nEffectScope (LIFO) · Services · Events · Priority Waterfalls\nTopological mount_all() · entry_points + AppSettings.feature_plugins"]
    Cat["ExecutorCatalog\nSingle source of truth for execution backends"]
    Pol["HostReceiptPolicy\nBridges receipt/* waterfalls into Ledger"]
  end

  subgraph Plugins["Built-in & Third-Party FeaturePlugins (pivot_app/features.py)"]
    P1["CoreLoopsPlugin"]
    P2["ExecutorsFeaturePlugin"]
    P3["CapabilitiesFeaturePlugin"]
    P4["SchedulesFeaturePlugin"]
    P5["TakeoverFeaturePlugin"]
    P6["FeedbackFeaturePlugin"]
    P7["Your Custom FeaturePlugin\n(0 kernel edits)"]
  end

  subgraph Ledger["Frozen ACID Core (pivot_ledger)"]
    PG["PostgreSQL Ledger (9 Core Tables)\nAlembic 0005 partial index ix_messages_task_inflight\nPure ReceiptPolicy seam · Transactional Leases & Gates"]
  end

  UI --> Edge --> Kernel
  Plugins --> Host
  Host --> Pol --> PG
  Cat --> Host
```

## 2. Why This Architecture Exceeds DSH

| Capability | DSH (`deepseek-harness`) | Pivot2 Microkernel |
| :--- | :--- | :--- |
| Plugin Lifecycle & Teardown | Cordis `EffectScope` + Services | Native zero-dep `EffectScope` (LIFO sync/async, supervised tasks, atomic rollback) + topological `PluginHost` |
| Interception Hooks | Priority Waterfalls (`agent/pre-step`, `tools/pre-execute`) | Priority Waterfalls (`turn/pre-commit`, `receipt/check`, `receipt/hold-review`, `receipt/evaluate-delivery`) + Events (`turn/post-commit`) |
| Persistence & Durability | In-memory session state | Transactional PostgreSQL 17 ACID Ledger with row locks, fencing tokens, and PG partial index `ix_messages_task_inflight` |
| Plugin Discovery | Static + manifest load | Standard Python `entry_points(group="pivot.feature_plugins")` + declarative `AppSettings.feature_plugins` + runtime `GET /api/v1/user/host/plugins` |
| Recovery Semantics | Process-local | Explicit operator reconciliation (`POST /daily/{thread}/proposals/{id}/reconcile`) + durable turn/lease recovery |
| Frontend Extensibility | Built-in views | Reactive `useViews()` + atomic `registerPluginBundle()` with LIFO rollback across 6 typed UI slots |
| Deployment | Single-host CLI | Cross-platform atomic slot engine (`./pivot slot`) with SHA256 verification, Alembic migration guard, health-probe auto-rollback, and `systemd` (CVM Linux) / `launchd` (macOS) generation |

## 3. Plugging In a New Backend Feature (Zero Kernel Edits)

Implement a zero-kernel-edit plugin using `ExtensionBase` (`pivot_app/ext_sdk.py`):

```python
from pivot_app.ext_sdk import ExtensionBase, ExtensionContext

class MyBillingPlugin(ExtensionBase):
    name = "billing"
    requires = ("user_router", "ledger")
    provides = ("billing_service",)

    def configure(self, ctx: ExtensionContext) -> None:
        # Namespace-isolated ACID KV persistence in PostgreSQL (zero migrations needed!)
        ctx.storage.set("last_plan", "pro")

        @ctx.get("/ext/billing/summary")
        def summary():
            return {"ok": True, "plan": ctx.storage.get("last_plan")}

        ctx.on_receipt_check(lambda payload, nxt: nxt(), priority=50)
        ctx.on_turn_post_commit(lambda ev: None)
```

Extensions support **full-stack live hot-toggle** (backend `FeaturePlugin` + frontend `UIPluginBundle` mount/unmount together without reload) via `POST /api/v1/user/host/extensions/{ext_id}/toggle` and **插件 → 微内核扩展**.

Register it without touching Pivot core:
- **Option A (Zero-Config Drop-in — Fastest)**: Run `./pivot plugin new my-extension` to generate `extensions/my-extension/` (`plugin.toml`, `backend.py`, `frontend.ts`, `test_plugin.py`). Both backend `FeaturePlugin` and frontend `UIPluginBundle` auto-discover on next start with fault isolation!
- **Option B (Python Package)**: Declare `[project.entry-points."pivot.feature_plugins"]` in your package's `pyproject.toml`.
- **Option C (Config / Tests)**: Add `"my_pkg.billing:MyBillingPlugin"` to `AppSettings.feature_plugins`, or pass `create_app(cfg, extra_plugins=(MyBillingPlugin(),))`.

Inspect mounted plugins, drop-in extensions, diagnostics, services, and active hooks at runtime via `GET /api/v1/user/host/plugins` or in the UI under **插件 → 微内核扩展**.

## 3b. Plugging In a New Worker Execution Backend (Zero Worker Edits)

Register a 5th execution backend (e.g. DSH headless, OpenCode, Aider) via `pivot_worker.registry.register_executor_plugin(name, adapter)`, Python `entry_points(group="pivot.worker_executors")`, or a declarative `executor.toml`.

## 4. Plugging In a New Frontend Capability (Zero Core Edits)

Use `registerPluginBundle()` from `frontend/src/registry/plugins.ts`:

```ts
import { lazy } from 'react'
import { registerPluginBundle } from '../registry/plugins'

const unmount = registerPluginBundle({
  id: 'ext.billing',
  name: 'Billing Extension',
  views: [
    {
      screen: { id: 'billing', title: '账单', visible: () => true, mount: lazy(() => import('./BillingScreen')) },
      renderer: { kind: 'invoice', card: lazy(() => import('./InvoiceCard')) },
      statusBar: { id: 'quota-bar', title: '配额', order: 20, mount: lazy(() => import('./QuotaPill')) },
      cardActions: [{ id: 'export-pdf', label: '导出 PDF', order: 10, run: async () => {} }],
    },
  ],
})
```

All slots update reactively via `useViews()`, artifact renderers resolve dynamically via `resolveArtifactRenderer()`, and any setup error triggers LIFO rollback.

## 5. Unified CVM (Linux) & Mac Atomic Slot Deployment

Both CVM Linux (primary production workbench) and macOS (local dev & fallback) share the exact same atomic slot engine (`deploy/slot_engine.py`):

```bash
# 1. Build deterministic portable archive + manifest
./pivot slot build --repo . --out ./dist

# 2. Verify SHA256 + Alembic migration compatibility & unpack into immutable slot
./pivot slot install --base /srv/pivot2 --archive ./dist/pivot-*.tar --manifest ./dist/pivot-*.manifest.json

# 3. Atomically switch `current` symlink with auto-rollback if health probe fails
./pivot slot activate --base /srv/pivot2 --build <40-char-sha> --health-url http://127.0.0.1:8441/api/health

# 4. Instant atomic rollback to previous healthy slot
./pivot slot rollback --base /srv/pivot2

# 5. Generate native supervisor unit (systemd on CVM Linux, launchd on macOS)
./pivot slot service-unit --base /srv/pivot2 --platform linux   # CVM
./pivot slot service-unit --base /srv/pivot2 --platform darwin  # macOS

# 6. One-command atomic deploy from Mac to CVM over SSH (supports --dry-run)
./pivot slot deploy --ssh ubuntu@your-cvm --base /srv/pivot2 --health-url http://127.0.0.1:8441/api/health
```

Set `"owner_workbench": true` in CVM gateway config to unlock the full owner workbench (Worker dispatch, task actions, gates, followups, Daily Agent config proposals, and microkernel plugin introspection) while keeping default public-cloud deployments strictly restricted.
