"""Navigation page registry.

Adding a future page (e.g. pak01 baseline index or VTF workshop) only needs a
new PageSpec entry and a builder method on MainWindow; the shell iterates this
registry without hard-coding tabs.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class PageSpec:
    page_id: str
    title: str
    icon: str
    builder: str
    index_attr: str | None = None


PAGE_SPECS: tuple[PageSpec, ...] = (
    PageSpec("library", "模组库", "layers", "_build_library_tab"),
    PageSpec("conflicts", "冲突中心", "alert", "_build_conflicts_tab"),
    PageSpec("coverage", "覆盖率雷达", "activity", "_build_coverage_tab", "coverage_tab_index"),
    PageSpec("studio", "制作工坊", "wand", "_build_studio_tab", "studio_tab_index"),
    PageSpec("deploy", "部署与还原", "deploy", "_build_deploy_tab"),
)

__all__ = ["PAGE_SPECS", "PageSpec"]
