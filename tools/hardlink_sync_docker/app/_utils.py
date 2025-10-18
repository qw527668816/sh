import os
from importlib.machinery import SourceFileLoader
from types import ModuleType
from typing import Any


def _real_impl_path(module_filename: str) -> str:
    # Locate sibling directory with hyphen name
    here = os.path.dirname(__file__)
    tools_dir = os.path.dirname(os.path.dirname(here))
    real_dir = os.path.join(tools_dir, 'hardlink-sync-docker', 'app')
    return os.path.join(real_dir, module_filename)


def load_impl(module_filename: str, module_name: str) -> ModuleType:
    path = _real_impl_path(module_filename)
    return SourceFileLoader(module_name, path).load_module()  # type: ignore
