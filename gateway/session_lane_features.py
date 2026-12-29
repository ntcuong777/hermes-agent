"""Which session-lane features this fork has removed from upstream-owned core files (fork-owned).

Plugins of the nix-darwin repo (hermes/plugins) carry the code of these features and enable each one only
when its id is listed here. A core that still has a feature's code lists nothing (or lacks this module), so
a plugin never applies a feature twice. A change that removes a feature's core code adds its id in the SAME
commit as the removal. An id stays listed after its feature is retired: the code is still gone from core.

Ids: "repaint" (stage B1), "rescue" and "gates" (B3), "forward" (B4), "pills" (B5), "model" (B6),
"wake" (B7).

Spec 08b (the personal features that are not lanes): "workspaces" (B9), "workspace-seed" (B10), "workspace-slash" (B11),
"settle" (B12), "wake" (B13, replaces the id of spec 08 B7), "residue" (B14), "p27" and "diagnostics" (B15).
"""

REMOVED_FROM_CORE: frozenset = frozenset({"diagnostics", "forward", "gates", "model", "p27", "pills", "repaint", "rescue", "residue", "settle", "wake", "workspace-seed", "workspace-slash", "workspaces"})

#: The plugin that serves each id in REMOVED_FROM_CORE (the plugin's manifest name), or None for a feature retired on
#: purpose. With a named plugin absent, disabled or ungranted the core runs without the feature and says so once at
#: startup (hermes_cli/core_patches_missing.py); a retired feature says nothing. Every removed id has an entry.
SERVED_BY: dict = {
    "pills": "viewer-sync", "settle": "viewer-sync",
    "workspaces": "chat-workspaces", "workspace-seed": "chat-workspaces", "workspace-slash": "chat-workspaces",
    "p27": "config-seams",
    "diagnostics": None, "forward": None, "gates": None, "model": None, "repaint": None, "rescue": None,
    "residue": None, "wake": None,
}
