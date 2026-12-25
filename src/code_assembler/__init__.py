"""
Code Assembler Pro - A tool for consolidating source code for LLM analysis.
"""

from .archive import ZipResult, assemble_zip
from .codemaps import code_maps
from .config import AssemblerConfig
from .constants import __version__
from .core import assemble_codebase, assemble_from_config, assemble_modules
from .interactive import run_interactive_mode

__all__ = [
    "assemble_codebase",
    "assemble_from_config",
    "assemble_modules",
    "assemble_zip",
    "ZipResult",
    "code_maps",
    "AssemblerConfig",
    "run_interactive_mode",
    "__version__",
]
