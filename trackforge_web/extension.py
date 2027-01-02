"""The extension that connects the Claude app on a computer with this TrackForge (.mcpb, https://github.com/modelcontextprotocol/mcpb). It is made when somebody
asks for it, with the address he is at; the key is not in it, the app asks for it and keeps it in the safe of the system."""
import io
import json
import zipfile

from . import agent, config


def manifest(url):
    return {
        "manifest_version": "0.3", "name": "trackforge", "display_name": "TrackForge", "version": config.VERSION,
        "description": "Dubs and subtitles for films: TrackForge measures whether they fit, makes the film and repairs the library.",
        "author": {"name": "MasekLab", "url": "https://github.com/maseklab"}, "repository": {"type": "git", "url": "https://github.com/maseklab/trackforge"},
        "documentation": f"https://github.com/maseklab/trackforge/blob/{'dev' if '-dev' in config.VERSION else 'main'}/docs/agent.md", "support": "https://github.com/maseklab/trackforge/issues", "license": "MIT", "icon": "icon.png",
        "server": {"type": "node", "entry_point": "server/index.js", "mcp_config": {"command": "node", "args": ["${__dirname}/server/index.js"],
                                                                                 "env": {"TRACKFORGE_URL": "${user_config.url}", "TRACKFORGE_KEY": "${user_config.key}"}}},
        "tools": [{"name": a.name, "description": a.title} for a in agent.ACTIONS.values()], "tools_generated": True,
        "compatibility": {"platforms": ["win32", "darwin", "linux"], "runtimes": {"node": ">=18.0.0"}},
        "user_config": {
            "url": {"type": "string", "title": "Address of TrackForge", "description": "The address you open TrackForge at in your network, for example http://nas:8484", "required": True, "default": url},
            "key": {"type": "string", "title": "Key", "description": "Made in TrackForge: Settings → Security → Keys for programs", "required": True, "sensitive": True}}}


def build(url):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest(url), ensure_ascii=False, indent=2))
        for name, src in (("server/index.js", "index.js"), ("icon.png", "icon.png")):
            z.writestr(name, (config.WEB / "claude" / src).read_bytes())
    return out.getvalue()
