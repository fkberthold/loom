import json, configparser
from pathlib import Path
D = Path(__file__).resolve().parents[1] / "deploy"

def unit():
    c = configparser.ConfigParser(strict=False, interpolation=None)
    c.optionxform = str
    c.read(D / "mempalace-hub.service")
    return c

def test_unit_runs_loopback_hub_without_idle_exit():
    s = unit()["Service"]
    assert s["ExecStart"] == "/home/fkberthold/.local/bin/mempalace serve --host 127.0.0.1 --port 8765"
    envs = [v for k, v in unit().items("Service") if k == "Environment"] or [s["Environment"]]
    joined = " ".join(envs)
    assert "MEMPALACE_MCP_IDLE_HOURS=0" in joined
    assert "LD_LIBRARY_PATH=/run/current-system/sw/share/nix-ld/lib" in joined
    assert s["Restart"] == "on-failure"

def test_config_pins_palace_backend_model():
    c = json.loads((D / "mempalace-config.json").read_text())
    assert c == {"palace_path": "/home/fkberthold/.mempalace/loom/palace",
                 "backend": "sqlite_exact", "embedding_model": "minilm"}

def test_mcp_entry_has_no_mempalace_env():
    e = json.loads((D / "claude-mcp-entry.json").read_text())
    assert e["type"] == "stdio" and e["command"] == "/home/fkberthold/.local/bin/mempalace-mcp"
    assert not [k for k in e.get("env", {}) if k.startswith("MEMPALACE_")]
