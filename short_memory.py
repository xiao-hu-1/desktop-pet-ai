"""短期记忆模块 —— 列表存储最近 N 轮对话，JSON 持久化。

数据格式: [{"role": "user"|"assistant", "content": "..."}, ...]
"""

import json
import os


class ShortMemory:
    """轮次型短期记忆，支持自动裁剪和 JSON 持久化。"""

    _DEFAULT_SAVE_PATH = os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "pet_memory_db", "short_memory.json"
    )

    def __init__(self, max_rounds: int = 20, context_rounds: int = 5,
                 save_path: str | None = None):
        self.max_rounds = max_rounds
        self.context_rounds = context_rounds
        self.save_path = save_path or self._DEFAULT_SAVE_PATH
        self._turns: list[dict] = []

    # ── 读写 ────────────────────────────────────────────

    def add_turn(self, role: str, content: str) -> None:
        """添加一轮对话（role = "user" 或 "assistant"）。"""
        if not content or not content.strip():
            return
        self._turns.append({"role": role, "content": content.strip()})
        self._trim()

    def get_context(self, rounds: int | None = None) -> list[dict]:
        """返回最近 N 轮对话，可直接拼入 Coze additional_messages。"""
        n = rounds if rounds is not None else self.context_rounds
        return self._turns[-n:] if self._turns else []

    def clear(self) -> None:
        self._turns.clear()

    def __len__(self) -> int:
        return len(self._turns)

    # ── 持久化 ──────────────────────────────────────────

    def save(self, path: str | None = None) -> None:
        """保存到 JSON 文件。"""
        target = path or self.save_path
        os.makedirs(os.path.dirname(target), exist_ok=True)
        with open(target, "w", encoding="utf-8") as f:
            json.dump(self._turns, f, ensure_ascii=False, indent=2)

    def load(self, path: str | None = None) -> bool:
        """从 JSON 文件加载记忆。成功返回 True。"""
        target = path or self.save_path
        if not os.path.exists(target):
            return False
        try:
            with open(target, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, list):
                self._turns = data
                self._trim()
                return True
        except (json.JSONDecodeError, OSError):
            pass
        return False

    # ── 内部 ────────────────────────────────────────────

    def _trim(self) -> None:
        """超过 max_rounds 时裁剪最旧的对话。"""
        max_items = self.max_rounds * 2  # 每轮=user+assistant 两条
        if len(self._turns) > max_items:
            self._turns = self._turns[-max_items:]
