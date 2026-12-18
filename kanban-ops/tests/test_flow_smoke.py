import argparse

import kanban_ops_plugin as plugin


def test_setup_declares_every_command():
    parser = plugin.setup(argparse.ArgumentParser())
    for name in plugin.COMMANDS:
        assert parser.parse_args([name]).command == name


def test_every_command_has_a_real_handler():
    parser = plugin.setup(argparse.ArgumentParser())
    for name in plugin.COMMANDS:
        args = parser.parse_args([name])
        assert callable(args.handler)
        assert args.handler.__name__.startswith("_cmd_")


def test_register_registers_flow_cli():
    calls = []
    ctx = type("Ctx", (), {"register_cli_command": lambda self, *a, **k: calls.append((a, k))})()
    plugin.register(ctx)
    assert calls and calls[0][0][0] == "flow"


def test_stats_on_a_missing_board_exits_zero(tmp_path, capsys):
    code = plugin.main(["stats", "--db", str(tmp_path / "absent.db")])
    assert code == 0
    assert "no board" in capsys.readouterr().out.lower()


def test_observe_on_a_missing_board_exits_zero(tmp_path, capsys):
    code = plugin.main(["observe", "--db", str(tmp_path / "absent.db"), "--state", str(tmp_path / "observed.json")])
    assert code == 0
    assert "no board" in capsys.readouterr().out.lower()


def test_dispatch_without_a_handler_fails_closed():
    assert plugin.dispatch(argparse.Namespace()) == 2


def test_stats_on_a_named_board_with_a_missing_db_exits_nonzero(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.setenv("HERMES_KANBAN_BOARD", "demo")
    monkeypatch.delenv("HERMES_KANBAN_DB", raising=False)
    code = plugin.main(["stats"])
    assert code == 1
    assert "board database missing" in capsys.readouterr().out.lower()
