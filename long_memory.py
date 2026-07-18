"""长期记忆模块 —— 完全通过 HTTP 调用嵌入服务。

embed_service 运行在独立 venv 进程中，包含 chromadb + embedding 模型。
主进程不导入 chromadb，彻底避免 PyQt5 DLL 冲突。
"""

import requests
from concurrent.futures import ThreadPoolExecutor

EMBED_URL = "http://127.0.0.1:5001"


def check_embed_service(timeout: float = 3.0) -> bool:
    try:
        resp = requests.get(f"{EMBED_URL}/health", timeout=timeout)
        return resp.status_code == 200
    except Exception:
        return False


class LongMemoryStore:
    """长期向量记忆（全部通过 HTTP 调用 embed_service）。"""

    TOP_K = 3
    MAX_CONTEXT_CHARS = 200

    def __init__(self, top_k: int | None = None):
        self.top_k = top_k or self.TOP_K
        self._executor = ThreadPoolExecutor(max_workers=1)

    def warm_up(self) -> bool:
        """验证嵌入服务可用。"""
        if not check_embed_service():
            return False
        try:
            resp = requests.post(
                f"{EMBED_URL}/memory/add",
                json={"text": "__warmup__"},
                timeout=10.0,
            )
            return resp.status_code == 200
        except Exception:
            return False

    # ── 公开方法 ────────────────────────────────────────

    def add_memory(self, text: str, metadata: dict | None = None):
        """异步添加记忆。"""
        if not text or not text.strip():
            return
        self._executor.submit(self._add_memory_sync, text.strip())

    def add_memory_sync(self, text: str, metadata: dict | None = None):
        """同步添加记忆。"""
        self._add_memory_sync(text.strip() if text else "")

    def query_memory(self, query_text: str, top_k: int | None = None) -> list[str]:
        """语义检索。"""
        if not query_text or not query_text.strip():
            return []
        try:
            resp = requests.post(
                f"{EMBED_URL}/memory/query",
                json={"text": query_text.strip(), "top_k": top_k or self.top_k},
                timeout=10.0,
            )
            if resp.status_code == 200:
                return resp.json().get("memories", [])
        except Exception:
            pass
        return []

    def build_context(self, memories: list[str]) -> str:
        if not memories:
            return ""
        lines = "\n".join(f"  - {m}" for m in memories)
        return (
            f"[系统记忆] 以下是胡总和你过去的对话片段，请参考它们回答当前问题：\n"
            f"{lines}"
        )

    def count(self) -> int:
        try:
            resp = requests.get(f"{EMBED_URL}/memory/count", timeout=5.0)
            if resp.status_code == 200:
                return resp.json().get("count", 0)
        except Exception:
            pass
        return 0

    def shutdown(self):
        try:
            self._executor.shutdown(wait=True, cancel_futures=False)
        except Exception:
            pass

    def _add_memory_sync(self, text: str):
        try:
            requests.post(
                f"{EMBED_URL}/memory/add",
                json={"text": text},
                timeout=10.0,
            )
        except Exception:
            pass
