"""系统信息监控模块"""

import os
import logging
import psutil

logger = logging.getLogger("SystemMonitor")


class SystemMonitor:
    """系统监控：CPU、内存、电池、进程、文件浏览"""

    def __init__(self):
        # 首次调用 cpu_percent() 会阻塞 interval 秒，先触发一次非阻塞调用初始化
        psutil.cpu_percent(interval=None)

    def stop(self):
        """停止所有后台监控活动"""

    @staticmethod
    def get_cpu_usage() -> float:
        """返回当前 CPU 占用百分比（只读）。"""
        return psutil.cpu_percent(interval=0.5)

    @staticmethod
    def memory_percent() -> float:
        return psutil.virtual_memory().percent

    @staticmethod
    def battery_percent():
        """返回电池百分比，若无电池返回 None"""
        battery = psutil.sensors_battery()
        if battery is None:
            return None
        return int(battery.percent)

    @staticmethod
    def disk_usage(path: str = "C:\\") -> float:
        return psutil.disk_usage(path).percent

    # ── 系统查询（全部只读，不可修改文件）──────────────

    @staticmethod
    def get_top_processes(n: int = 3) -> list[tuple[str, float]]:
        """返回 CPU 占用最高的 n 个进程（只读）。

        psutil 的 cpu_percent() 首次调用返回 0，
        必须先初始化计数器 → 等待 → 再次调用才能拿到真实值。
        """
        import time
        try:
            # 1. 收集候选进程，初始化计数器
            candidates: list[psutil.Process] = []
            for p in psutil.process_iter(['name']):
                try:
                    p.cpu_percent()  # 初始化，返回值丢弃
                    candidates.append(p)
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue

            if not candidates:
                return [("未知", 0.0)]

            # 2. 等待足够时间让计数器积累
            time.sleep(0.5)

            # 3. 再次采样 → 拿到真实占用率
            # 过滤掉系统空闲伪进程（不代表实际占用）
            _SKIP_NAMES = {"system idle process", "system", "idle"}
            scored: list[tuple[str, float]] = []
            for p in candidates:
                try:
                    name = (p.info['name'] or "").strip().lower()
                    if name in _SKIP_NAMES:
                        continue
                    cpu = p.cpu_percent() or 0.0
                    if cpu > 0:
                        scored.append((p.info['name'] or "未知", cpu))
                except (psutil.NoSuchProcess, psutil.AccessDenied):
                    continue

            scored.sort(key=lambda x: x[1], reverse=True)
            return scored[:n] if scored else [("未知", 0.0)]

        except Exception as e:
            logger.info(f"get_top_processes 异常: {e}")
            return [("未知", 0.0)]

    @staticmethod
    def list_files(path: str) -> list[str]:
        """返回目录内容（只读，最多 50 项），目录以 / 结尾。"""
        try:
            items = os.listdir(path)
            result = []
            for name in sorted(items)[:50]:
                full = os.path.join(path, name)
                if os.path.isdir(full):
                    result.append(f"{name}/")
                else:
                    result.append(name)
            return result
        except FileNotFoundError:
            return [f"[路径不存在] {path}"]
        except PermissionError:
            return [f"[无权限访问] {path}"]
        except Exception as e:
            return [f"[错误] {e}"]

    # ── 天气模块（IP 定位 + 和风天气直查经纬度）─────────

    _DEFAULT_LAT = 39.9042
    _DEFAULT_LON = 116.4074

    def get_location(self) -> tuple[str, float, float]:
        """定位：ip-api.com → 兜底北京坐标。

        Returns: (city, lat, lon)
        """
        import requests as _r
        try:
            url = "http://ip-api.com/json/?lang=zh-CN"
            logger.info(f"ip-api 请求: {url}")
            resp = _r.get(url, timeout=3)
            if resp.status_code == 200:
                data = resp.json()
                c = data.get("city", "")
                la = data.get("lat")
                lo = data.get("lon")
                if c and la is not None and lo is not None:
                    logger.info(f"ip-api 成功: ({la}, {lo}) {c}")
                    return c, float(la), float(lo)
            logger.info(f"ip-api 数据不完整")
        except Exception as e:
            logger.info(f"ip-api 异常: {e}")

        logger.info(f"兜底: ({self._DEFAULT_LAT}, {self._DEFAULT_LON}) 北京")
        return "北京", self._DEFAULT_LAT, self._DEFAULT_LON

    def get_weather(self, lat: float, lon: float, city: str) -> str | None:
        """和风天气实时天气（经纬度直查，5s 超时）。"""
        key = os.environ.get("HEFENG_KEY", "")
        if not key:
            raise RuntimeError("未配置 HEFENG_KEY 环境变量")
        import requests as _r
        loc = f"{lon},{lat}"
        host = "pc63yydujp.re.qweatherapi.com"
        masked_key = key[:4] + "****" + key[-4:] if len(key) > 8 else "****"
        headers = {"X-QW-Api-Key": key, "Accept-Encoding": "gzip"}
        url = f"https://{host}/v7/weather/now"
        params = {"location": loc}
        logger.info(f"天气请求: {url}?location={loc} key={masked_key}")
        try:
            resp = _r.get(url, params=params, headers=headers, timeout=5)
            logger.info(f"天气响应: HTTP {resp.status_code}")
            if resp.status_code != 200:
                logger.info(f"响应头: {dict(resp.headers)}")
                body = resp.text[:200]
                logger.info(f"响应体(前200): {body}")
                try:
                    err_data = resp.json()
                    logger.info(f"JSON code: {err_data.get('code', 'N/A')}")
                except Exception:
                    pass
                return None
            data = resp.json()
            code = data.get("code", "")
            logger.info(f"天气 code: {code}")
            if code != "200":
                return None
            now = data.get("now", {})
            w_text = now.get("text", "未知")
            temp = now.get("temp", "?")
            feels = now.get("feelsLike", "?")
            logger.info(f"解析: {w_text} {temp}℃ 体感{feels}℃")
        except Exception as e:
            logger.info(f"天气请求异常: {e}")
            return None

        advice = self.get_weather_advice(lat, lon)
        advice_str = f"。{advice}" if advice else ""
        return f"胡总，{city}今天{w_text}，{temp}℃，体感{feels}℃{advice_str}。"

    def get_weather_advice(self, lat: float, lon: float) -> str | None:
        """和风天气生活指数（经纬度直查，5s 超时）。"""
        key = os.environ.get("HEFENG_KEY", "")
        if not key:
            raise RuntimeError("未配置 HEFENG_KEY 环境变量")
        import requests as _r
        loc = f"{lon},{lat}"
        host = "pc63yydujp.re.qweatherapi.com"
        masked_key = key[:4] + "****" + key[-4:] if len(key) > 8 else "****"
        headers = {"X-QW-Api-Key": key, "Accept-Encoding": "gzip"}
        url = f"https://{host}/v7/indices/1d"
        params = {"location": loc, "type": "0"}
        logger.info(f"指数请求: {url}?location={loc}&type=0 key={masked_key}")
        try:
            resp = _r.get(url, params=params, headers=headers, timeout=5)
            logger.info(f"指数响应: HTTP {resp.status_code}")
            if resp.status_code != 200:
                logger.info(f"指数响应体(前200): {resp.text[:200]}")
                return None
            data = resp.json()
            code = data.get("code", "")
            logger.info(f"指数 code: {code}")
            if code != "200":
                return None
            daily = data.get("daily", [])
            # 打印所有指数条目便于调试
            names = [f"{i.get('type','?')}:{i.get('name','?')}" for i in daily]
            logger.info(f"指数条目: {names}")
            # 按 type 匹配：3=穿衣, 1=运动, 5=紫外线
            for want_type in ("3", "1", "5"):
                for item in daily:
                    if str(item.get("type", "")) == want_type:
                        text = item.get("text", "")
                        if text:
                            logger.info(f"指数 type={want_type}({item.get('name','')}): {text}")
                            return self._filter_advice(text)
            print("[Weather] 所有指数均无 text")
        except Exception as e:
            logger.info(f"指数请求异常: {e}")
        return None

    @staticmethod
    def _filter_advice(text: str) -> str:
        """过滤女性化穿搭建议，适配男性用户。"""
        # 去掉女性化单品，避免重复
        remove = ["短裙", "裙子", "连衣裙", "吊带", "露肩", "雪纺", "蕾丝"]
        result = text
        for word in remove:
            # 去掉词及其前后的顿号/逗号/空格
            for sep in ["、", "，", ", ", " "]:
                result = result.replace(f"{sep}{word}{sep}", "、")
                result = result.replace(f"{sep}{word}", "")
                result = result.replace(f"{word}{sep}", "")
        # 清理连续标点
        while "、、" in result:
            result = result.replace("、、", "、")
        result = result.strip("、，, ")
        return result

    def get_weather_report(self) -> str:
        """整合入口：定位 → 天气 + 建议 → 拼接回复。"""
        city, lat, lon = self.get_location()
        result = self.get_weather(lat, lon, city)
        if result is not None:
            return result
        return "胡总，天气查询失败，请稍后再试"

    def summary(self) -> dict:
        return {
            "cpu": self.get_cpu_usage(),
            "memory": self.memory_percent(),
            "battery": self.battery_percent(),
        }
