"""Coze Bot API 对话模块 —— v3 异步流程：chat → 轮询 → 获取消息"""

import os
import time
import json
import requests
import logging

from utils import (
    ENABLE_SHORT_MEMORY, ENABLE_LONG_MEMORY,
    SHORT_MEMORY_CONTEXT_ROUNDS, LONG_MEMORY_TOP_K,
)

logger = logging.getLogger("PetBrain")


COOLDOWN_SEC = 3.0
POLL_INTERVAL_SEC = 0.8       # 轮询间隔
POLL_MAX_SEC = 30.0           # 最大等待时间
CHAT_TIMEOUT_SEC = 15         # HTTP 请求超时
STREAM_TIMEOUT_SEC = 30       # 流式请求超时（更长，因为是长连接）


class PetBrain:
    """宠物大脑：负责与 Coze Bot API v3 交互（异步提交 + 轮询 + 拉取消息）"""

    def __init__(self, monitor=None, short_memory=None, long_memory=None):
        self.api_url = os.environ.get(
            "COZE_API_URL", "https://api.coze.cn/v3"
        ).rstrip("/")
        self.token = os.environ.get("COZE_TOKEN", "")
        self.bot_id = os.environ.get("COZE_BOT_ID", "")
        self.user_id = "desktop_pet_user"
        self._monitor = monitor  # SystemMonitor 引用，供本地意图查询使用

        # 记忆模块（可选注入）
        self._short_memory = short_memory
        self._long_memory = long_memory

        self._session: requests.Session | None = None
        self._last_chat_time: float = 0.0

    @property
    def is_available(self) -> bool:
        """是否配置了 API（Token + Bot ID）。"""
        return bool(self.token and self.bot_id)

    @property
    def in_cooldown(self) -> bool:
        """是否在冷却中。"""
        return time.time() - self._last_chat_time < COOLDOWN_SEC

    def _get_session(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
            self._session.headers.update({
                "Authorization": f"Bearer {self.token}",
                "Content-Type": "application/json",
            })
        return self._session

    def shutdown(self):
        if self._session is not None:
            self._session.close()
            self._session = None

    # 安全限制：所有本地操作只读，不可删除或修改文件
    _DANGER_KW = ["删除", "修改", "改", "删", "移动", "重命名", "执行", "运行",
                   "写入", "创建", "新建", "覆盖", "移到", "复制到", "改名为"]

    def parse_intent(self, text: str) -> str | None:
        """检测用户意图，系统查询直接返回本地回复，否则返回 None 转 Coze。

        安全约束：所有本地操作只读（list_files 仅浏览目录），
        含删除/修改/移动/重命名/执行等危险关键词的请求会被拒绝。

        关键字映射：
          CPU / 占用 / 使用率 → get_cpu_usage + get_top_process
          文件 / 目录 / 文件夹 → list_files（只读）
          其他 → None（转 Coze 对话）
        """
        if not text:
            return None

        # ── 安全门：拒绝危险操作请求 ──
        if _match_any(text, self._DANGER_KW):
            return "胡总，我是只读助手，不能删除或修改文件哦～"

        # ── 天气查询（本地）──
        if _match_any(text, ["天气", "天气预报", "气温", "下雨", "下雪", "温度"]):
            if self._monitor is not None:
                try:
                    return self._monitor.get_weather_report()
                except RuntimeError as e:
                    return f"胡总，{e}"
            return "胡总，系统监控模块还没接上～"

        # ── CPU 查询 ──
        if _match_any(text, ["CPU", "cpu", "占用", "使用率", "卡不卡", "性能"]):
            if self._monitor is not None:
                cpu = self._monitor.get_cpu_usage()
                tops = self._monitor.get_top_processes(3)
                lines = [f"  {i+1}. {name}  {pc:.1f}%" for i, (name, pc) in enumerate(tops)]
                return f"胡总，当前 CPU 占用 {cpu:.0f}%。\n最占资源的 Top 3：\n" + "\n".join(lines)
            else:
                return "胡总，系统监控模块还没接上～"

        # ── 文件/目录浏览 ──
        FILE_NOUNS = ["文件", "目录", "文件夹", "桌面", "磁盘", "硬盘", "盘",
                      "C盘", "D盘", "C:", "D:", "c:", "d:"]
        FILE_ACTIONS = ["看看", "打开", "浏览", "显示", "列出", "有哪些", "有什么", "里面", "看下"]
        if _match_any(text, FILE_NOUNS) or _match_any(text, FILE_ACTIONS):
            path = _extract_path(text) or os.path.expanduser("~/Desktop")
            if self._monitor is not None:
                items = self._monitor.list_files(path)
                head = items[:30]
                body = "\n".join(f"  {i}" for i in head)
                more = f"\n  ... 还有 {len(items) - 30} 项" if len(items) > 30 else ""
                return f"胡总，{path} 下面有这些：\n{body}{more}"
            else:
                return "胡总，系统监控模块还没接上～"

        return None  # 非系统查询，交给 Coze

    # ── 记忆管理 ─────────────────────────────────────────

    def remember(self, user_text: str, assistant_text: str) -> None:
        """存储一轮对话到短期和长期记忆（长期异步）。失败不影响主流程。"""
        # 短期记忆
        if ENABLE_SHORT_MEMORY and self._short_memory is not None:
            try:
                self._short_memory.add_turn("user", user_text)
                self._short_memory.add_turn("assistant", assistant_text)
                self._short_memory.save()
            except Exception:
                pass

        # 长期记忆（异步写入）
        if ENABLE_LONG_MEMORY and self._long_memory is not None:
            try:
                memory_text = f"用户: {user_text}\n回复: {assistant_text}"
                self._long_memory.add_memory(memory_text)
            except Exception:
                pass

    def _build_memory_additional_messages(self, user_text: str) -> list[dict]:
        """构建记忆上下文消息，用于注入 Coze additional_messages。返回消息列表。"""
        messages: list[dict] = []

        # 长期记忆 → 格式化为一条用户消息
        if ENABLE_LONG_MEMORY and self._long_memory is not None:
            try:
                memories = self._long_memory.query_memory(
                    user_text, top_k=LONG_MEMORY_TOP_K
                )
                if memories:
                    context = self._long_memory.build_context(memories)
                    messages.append({
                        "role": "user",
                        "content": context,
                        "content_type": "text",
                    })
            except Exception:
                pass

        # 短期记忆 → 拼入最近 N 轮
        if ENABLE_SHORT_MEMORY and self._short_memory is not None:
            try:
                context = self._short_memory.get_context(
                    rounds=SHORT_MEMORY_CONTEXT_ROUNDS
                )
                for turn in context:
                    # 跳过空的或无效的消息
                    if turn.get("content", "").strip():
                        messages.append({
                            "role": turn.get("role", "user"),
                            "content": turn.get("content", ""),
                            "content_type": "text",
                        })
            except Exception:
                pass

        return messages

    # ── 公开接口 ───────────────────────────────────────────

    def chat(self, text: str) -> str | None:
        """发送消息并获取回复。冷却中或不可用时返回 None。

        Coze v3 异步流程：
        1. POST /v3/chat → 获取 chat_id + conversation_id
        2. 轮询 GET /v3/chat/retrieve 等待 status=completed
        3. GET /v3/chat/message/list → 解析 assistant 文本回复
        """
        # ── 冷却检查（在更新 _last_chat_time 之前）──────
        now = time.time()
        if now - self._last_chat_time < COOLDOWN_SEC:
            return None

        # ── 不可用则直接返回 ──
        if not self.is_available:
            return None

        # ── 标记冷却时间（确认 API 可用后再标记）──────
        self._last_chat_time = now

        session = self._get_session()

        # ── Step 1: POST /v3/chat ──
        data = self._post_chat(session, text)
        if data is None:
            return None

        chat_id = data.get("id")
        conversation_id = data.get("conversation_id")
        if not chat_id or not conversation_id:
            logger.info("响应缺少 chat_id 或 conversation_id")
            return None

        status = data.get("status", "")
        logger.info(f"chat_id={chat_id}, status={status}")

        # ── Step 2: 轮询等待完成 ──
        if not self._poll_until_completed(session, chat_id, conversation_id):
            logger.info("轮询超时或失败")
            return None

        # ── Step 3: 拉取消息列表 ──
        messages = self._fetch_messages(session, chat_id, conversation_id)
        return self._extract_reply(messages)

    def chat_stream(self, text: str):
        """流式对话生成器：逐块 yield assistant 文本回复（非阻塞）。

        Coze v3 流式流程：
        1. POST /v3/chat (stream=true) → SSE 响应
        2. 逐行解析 SSE 事件
        3. conversation.message.delta → yield 文本块
        4. conversation.chat.completed / done → 结束

        与 chat() 的区别：
        - stream=True（而非 False）
        - 使用 resp.iter_lines() 流式读取
        - 无需轮询和拉取消息列表
        - 返回生成器，调用方逐块消费
        """
        if not self.is_available:
            return

        now = time.time()
        if now - self._last_chat_time < COOLDOWN_SEC:
            return
        self._last_chat_time = now

        session = self._get_session()
        url = f"{self.api_url}/chat"

        # 构建记忆上下文 + 当前消息
        memory_msgs = self._build_memory_additional_messages(text)
        additional_messages = memory_msgs + [
            {"role": "user", "content": text, "content_type": "text"}
        ]

        try:
            resp = session.post(
                url,
                json={
                    "bot_id": self.bot_id,
                    "user_id": self.user_id,
                    "stream": True,
                    "auto_save_history": True,
                    "additional_messages": additional_messages,
                },
                timeout=STREAM_TIMEOUT_SEC,
                stream=True,
            )
        except requests.Timeout:
            logger.info("流式 POST 超时")
            return
        except Exception as e:
            logger.info(f"流式 POST 异常: {e}")
            return

        if resp.status_code != 200:
            logger.info(f"流式 HTTP {resp.status_code}: {resp.text[:200]}")
            resp.close()
            return

        # 强制 UTF-8 编码，防止 requests 自动检测错误导致中文乱码
        resp.encoding = "utf-8"

        try:
            current_event: str | None = None
            chat_completed = False

            for raw_line in resp.iter_lines(decode_unicode=False):
                if raw_line is None:
                    continue
                # 显式 UTF-8 解码，每行独立处理
                try:
                    line = raw_line.decode("utf-8").strip()
                except UnicodeDecodeError:
                    continue

                if not line:
                    continue

                # SSE 事件行: "event: <name>"
                if line.startswith("event:"):
                    current_event = line[6:].strip()
                    continue

                # SSE 数据行: "data: <json>"
                if line.startswith("data:"):
                    data_str = line[5:].strip()
                    if data_str == "[DONE]":
                        break

                    try:
                        data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    event_type = current_event or ""

                    if event_type == "conversation.message.delta":
                        content = data.get("content", "")
                        if content:
                            yield content

                    elif event_type == "conversation.chat.completed":
                        chat_completed = True
                        break

            if not chat_completed:
                logger.info("流式结束（未收到 chat.completed）")

        except requests.Timeout:
            logger.info("流式读取超时")
        except Exception as e:
            logger.info(f"流式读取异常: {e}")
        finally:
            resp.close()

    # ── Step 1: 发起对话 ──────────────────────────────────

    def _post_chat(self, session: requests.Session, text: str) -> dict | None:
        """POST /v3/chat，返回 data 字段 dict。"""
        url = f"{self.api_url}/chat"
        memory_msgs = self._build_memory_additional_messages(text)
        additional_messages = memory_msgs + [
            {"role": "user", "content": text, "content_type": "text"}
        ]
        try:
            resp = session.post(
                url,
                json={
                    "bot_id": self.bot_id,
                    "user_id": self.user_id,
                    "stream": False,
                    "auto_save_history": True,
                    "additional_messages": additional_messages,
                },
                timeout=CHAT_TIMEOUT_SEC,
            )
            if resp.status_code == 200:
                body = resp.json()
                code = body.get("code", -1)
                if code != 0:
                    msg = body.get("msg", "")
                    logger.info(f"API 错误 code={code}: {msg[:300]}")
                    return None
                return body.get("data", {})
            else:
                logger.info(f"HTTP {resp.status_code}: {resp.text[:300]}")
        except requests.Timeout:
            logger.info("POST /chat 超时")
        except Exception as e:
            logger.info(f"POST /chat 异常: {e}")
        return None

    # ── Step 2: 轮询等待完成 ─────────────────────────────

    def _poll_until_completed(
        self, session: requests.Session, chat_id: str, conversation_id: str
    ) -> bool:
        """轮询 GET /v3/chat/retrieve 直到 completed / failed。

        Returns True on completed, False on timeout / failed / error.
        """
        url = f"{self.api_url}/chat/retrieve"
        params = {"chat_id": chat_id, "conversation_id": conversation_id}
        deadline = time.time() + POLL_MAX_SEC

        while time.time() < deadline:
            time.sleep(POLL_INTERVAL_SEC)
            try:
                resp = session.get(url, params=params, timeout=10)
                if resp.status_code != 200:
                    logger.info(f"轮询 HTTP {resp.status_code}")
                    continue

                body = resp.json()
                status = body.get("data", {}).get("status", "")
                if status in ("completed", "failed", "requires_action"):
                    logger.info(f"最终状态: {status}")
                    return status == "completed"
            except Exception as e:
                logger.info(f"轮询异常: {e}")

        logger.info("轮询超时")
        return False

    # ── Step 3: 拉取消息 ─────────────────────────────────

    def _fetch_messages(
        self, session: requests.Session, chat_id: str, conversation_id: str
    ) -> list[dict]:
        """GET /v3/chat/message/list → 返回消息列表。"""
        url = f"{self.api_url}/chat/message/list"
        params = {"chat_id": chat_id, "conversation_id": conversation_id}
        try:
            resp = session.get(url, params=params, timeout=10)
            if resp.status_code == 200:
                body = resp.json()
                if body.get("code") == 0:
                    data = body.get("data", [])
                    # data 可能是 list 或 dict 包裹
                    if isinstance(data, dict):
                        return data.get("messages", [])
                    return data if isinstance(data, list) else []
                else:
                    logger.info(f"消息列表 API 错误: {body.get('msg', '')[:200]}")
            else:
                logger.info(f"消息列表 HTTP {resp.status_code}")
        except Exception as e:
            logger.info(f"获取消息异常: {e}")
        return []

    # ── 解析回复 ─────────────────────────────────────────

    def _extract_reply(self, messages: list[dict]) -> str | None:
        """从消息列表中提取 assistant 的纯文本回复。

        跳过 JSON 格式的系统消息（如 generate_answer_finish）。
        """
        if not messages:
            logger.info("消息列表为空")
            return None

        for msg in messages:
            if msg.get("role") != "assistant":
                continue
            content = msg.get("content", "")
            content_type = msg.get("content_type", "text")
            if content_type != "text" or not content:
                continue
            # 跳过 JSON 系统消息
            if content.startswith('{"msg_type"'):
                continue
            # 返回第一条有效文本回复
            return content

        logger.info("未找到 assistant 文本回复")
        return None


# ══════════════════════════════════════════════════════
#  意图解析辅助函数（模块级，供 parse_intent 使用）
# ══════════════════════════════════════════════════════

def _match_any(text: str, keywords: list[str]) -> bool:
    """任意关键词命中即返回 True。"""
    return any(kw in text for kw in keywords)


def _extract_path(text: str) -> str | None:
    """尝试从文本中提取路径（含盘符或斜杠）。"""
    import re
    # 匹配 C:\xxx 或 D:/xxx 或 /home/xxx 格式
    m = re.search(r"[A-Za-z]:[\\/][^\s]*|/[^\s]*/", text)
    if m:
        raw = m.group().rstrip("，。,.")
        # 如果路径以文件结尾，取目录名
        if not raw.endswith(("\\", "/")):
            # 检查是否是目录
            import os
            if os.path.isdir(raw):
                return raw
            # 否则取父目录
            parent = os.path.dirname(raw)
            if parent and os.path.isdir(parent):
                return parent
        return raw
    return None
