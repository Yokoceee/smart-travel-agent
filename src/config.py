"""全局配置：路径解析、环境变量、数据源开关。"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = PROJECT_ROOT / "data"
CACHE_DIR = DATA_DIR / "cache"
RUNS_DIR = DATA_DIR / "runs"

# 项目内自带的可移植 Node（scripts/setup_node.ps1 安装）
TOOLS_DIR = PROJECT_ROOT / ".tools"
NODE_BIN = TOOLS_DIR / "node"
NODE_EXE = NODE_BIN / "node.exe"
NODE_MODULES = NODE_BIN / "node_modules"

load_dotenv(PROJECT_ROOT / ".env")


@dataclass
class Settings:
    amap_key: str = ""
    deepseek_key: str = ""
    flyai_key: str = ""
    data_mode: str = "real"
    trace_enabled: bool = True

    deepseek_base_url: str = "https://api.deepseek.com"
    # 官方文档（api-docs.deepseek.com）注明：模型名请使用 deepseek-flash。
    # 旧名 deepseek-v4-flash 仍可调用，但底层已切换为 DeepSeek-V4.1-Flash，按 Flash 计费。
    deepseek_model: str = "deepseek-flash"

    # 是否开启深度思考模式。Agent 编排任务建议开启。
    deepseek_thinking: bool = True
    deepseek_reasoning_effort: str = "high"

    warnings: list[str] = field(default_factory=list)

    @property
    def use_real_data(self) -> bool:
        return self.data_mode.lower() == "real"

    def ensure_dirs(self) -> None:
        for d in (DATA_DIR, CACHE_DIR, RUNS_DIR):
            d.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    s = Settings(
        amap_key=os.getenv("AMAP_MAPS_API_KEY", "").strip(),
        deepseek_key=os.getenv("DEEPSEEK_API_KEY", "").strip(),
        flyai_key=os.getenv("FLYAI_API_KEY", "").strip(),
        data_mode=os.getenv("DATA_MODE", "real").strip(),
        trace_enabled=os.getenv("TRACE_ENABLED", "true").strip().lower()
        in {"1", "true", "yes", "on"},
    )
    if s.use_real_data and not s.amap_key:
        s.warnings.append("未配置 AMAP_MAPS_API_KEY，高德相关能力（天气/路线/POI详情）将不可用")
    if not s.deepseek_key:
        s.warnings.append("未配置 DEEPSEEK_API_KEY，LLM 相关能力不可用")
    return s


def subprocess_env() -> dict[str, str]:
    """构造带项目内 Node 的子进程环境变量。"""
    env = os.environ.copy()
    env["PATH"] = str(NODE_BIN) + os.pathsep + env.get("PATH", "")
    return env
