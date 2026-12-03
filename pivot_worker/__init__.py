"""pivot_worker: zero-dependency Worker host and pluggable Executor SPI."""

from pivot_worker.config import WorkerConfig
from pivot_worker.executors import ClaudeCodeExecutor, ExecutorCapabilities, ExecutorMeta, FakeExecutor, discover_executors, load_toml_executor
from pivot_worker.host import WorkerHost
from pivot_worker.protocol import WorkerHttpClient

__all__ = [
    "ClaudeCodeExecutor",
    "ExecutorCapabilities",
    "ExecutorMeta",
    "FakeExecutor",
    "WorkerConfig",
    "WorkerHost",
    "WorkerHttpClient",
    "discover_executors",
    "load_toml_executor",
]
