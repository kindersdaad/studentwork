"""图表输出辅助：统一字体、配色、尺寸，输出到 charts/ 目录。"""
from __future__ import annotations

import os

import matplotlib

matplotlib.use("Agg")  # 无界面后端，便于在终端 / 容器中运行
import matplotlib.pyplot as plt  # noqa: E402

CHARTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "charts")

# 配色方案（对色盲友好）
COLORS = ["#4C72B0", "#DD8452", "#55A868", "#C44E52", "#8172B3"]

_setup_done = False


def setup_style() -> None:
    global _setup_done
    if _setup_done:
        return
    plt.rcParams["font.sans-serif"] = [
        "Microsoft YaHei",
        "SimHei",
        "WenQuanYi Zen Hei",
        "Noto Sans CJK SC",
        "DejaVu Sans",
    ]
    plt.rcParams["axes.unicode_minus"] = False
    plt.rcParams["figure.dpi"] = 110
    plt.rcParams["savefig.dpi"] = 150
    plt.rcParams["axes.grid"] = True
    plt.rcParams["grid.alpha"] = 0.3
    _setup_done = True


def new_figure(width: float = 8.0, height: float = 4.5):
    setup_style()
    fig, ax = plt.subplots(figsize=(width, height))
    return fig, ax


def save(fig, filename: str) -> str:
    """保存图表到 charts/<filename> 并返回绝对路径。"""
    os.makedirs(CHARTS_DIR, exist_ok=True)
    path = os.path.join(CHARTS_DIR, filename)
    fig.tight_layout()
    fig.savefig(path, bbox_inches="tight")
    plt.close(fig)
    return path
