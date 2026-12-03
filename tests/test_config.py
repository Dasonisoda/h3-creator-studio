

def test_studio_provider_needs_no_llm_endpoint(tmp_path):
    """provider = "studio" なら [llm] の接続先・モデル・キーは要らず、studio に毎回聞く(llm.resolve_studio)。"""
    import tomllib
    from yuzu_agent.config import Config
    from yuzu_agent.llm import LLM
    cfg = tmp_path / "config.toml"
    cfg.write_text('[llm]\nprovider = "studio"\n[studio]\nroot = "' + str(tmp_path) + '"\nurl = "http://127.0.0.1:8700"\n[app]\nport = 8711\n', encoding="utf-8")
    c = Config.load(cfg)
    assert c.provider == "studio" and c.base_url == "" and c.model == "" and c.api_key() == ""
    llm = LLM(c)
    assert llm.base_url == "" and llm.model == ""
    llm._studio = {"base_url": "http://127.0.0.1:8701/v1", "model": "gemma"}
    assert llm.base_url == "http://127.0.0.1:8701/v1" and llm.model == "gemma"
    tomllib.loads(cfg.read_text(encoding="utf-8"))


def test_redact_with_no_key_leaves_text_alone(tmp_path):
    from yuzu_agent.config import Config
    cfg = tmp_path / "config.toml"
    cfg.write_text('[llm]\nprovider = "studio"\n[studio]\nroot = "' + str(tmp_path) + '"\nurl = "http://127.0.0.1:8700"\n', encoding="utf-8")
    c = Config.load(cfg)
    assert c.redact('{"role": "assistant"}') == '{"role": "assistant"}'


def test_thinking_follows_provider_unless_fixed(tmp_path):
    """思考は provider = "studio" なら要求ごとに ON(auto)、"openai" なら触らない。"on" / "off" で固定できる。"""
    from yuzu_agent.config import Config
    base = '[studio]\nroot = "' + str(tmp_path) + '"\nurl = "http://127.0.0.1:8700"\n'
    cfg = tmp_path / "config.toml"
    cfg.write_text('[llm]\nprovider = "studio"\n' + base, encoding="utf-8")
    assert Config.load(cfg).wants_thinking()
    cfg.write_text('[llm]\nprovider = "studio"\nthinking = "off"\n' + base, encoding="utf-8")
    assert not Config.load(cfg).wants_thinking()
    cfg.write_text('[llm]\nbase_url = "http://x/v1"\nmodel = "m"\napi_key_file = "k"\n' + base, encoding="utf-8")
    assert not Config.load(cfg).wants_thinking()
    cfg.write_text('[llm]\nbase_url = "http://x/v1"\nmodel = "m"\napi_key_file = "k"\nthinking = "on"\n' + base, encoding="utf-8")
    c = Config.load(cfg)
    assert c.wants_thinking() and c.context_tokens == 0


def test_studio_python_picks_the_platform_venv(tmp_path):
    """studio の MCP サーバは studio の仮想環境の Python で動かす: Windows は .venv\\Scripts\\python.exe、それ以外は .venv/bin/python。"""
    import os
    from yuzu_agent.mcp_client import studio_python
    if os.name != "nt":
        assert studio_python(tmp_path) == tmp_path / ".venv" / "bin" / "python"
    (tmp_path / ".venv" / "Scripts").mkdir(parents=True)
    (tmp_path / ".venv" / "Scripts" / "python.exe").write_text("")
    assert studio_python(tmp_path) == tmp_path / ".venv" / "Scripts" / "python.exe"
