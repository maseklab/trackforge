"""TrackForge core – the computing part of TrackForge without any window.

Measuring and deciding (audio roles, sync, DTS cores) for the desktop app, the command line and HB Cluster.
The package uses relative imports only, so it can be copied under another name. It never reads the configuration
of any application: tool paths and settings come as parameters (trackforge_core.context.Ctx).

Command line:  python -m trackforge_core --help
"""
__version__ = "0.35.0-dev.10"  # maintained by scripts/bump_version.py – do not edit by hand
SCHEMA = 1                     # version of the JSON output of the command line (raised on incompatible changes)

from .context import Cancelled, Ctx, ToolError, Tools  # noqa: E402

__all__ = ["Cancelled", "Ctx", "ToolError", "Tools", "__version__", "SCHEMA"]
