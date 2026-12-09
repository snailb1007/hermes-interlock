import argparse

import batch_integrate_plugin as plugin


def test_setup_declares_every_command():
    parser = plugin.setup(argparse.ArgumentParser())
    for name in plugin.COMMANDS:
        assert parser.parse_args([name]).command == name


def test_commands_exit_2_until_implemented():
    parser = plugin.setup(argparse.ArgumentParser())
    for name in plugin.COMMANDS:
        assert plugin.dispatch(parser.parse_args([name])) == 2


def test_register_registers_integrate_cli():
    calls = []
    ctx = type("Ctx", (), {"register_cli_command": lambda self, *a, **k: calls.append((a, k))})()
    plugin.register(ctx)
    assert calls and calls[0][0][0] == "integrate"
