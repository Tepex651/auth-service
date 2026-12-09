import sys
from types import SimpleNamespace

import pytest

from app import cli


@pytest.fixture
def create_admin_cli(monkeypatch, mocker):
    monkeypatch.setattr(sys, "argv", ["app.cli", "create-admin"])
    mocker.patch.object(cli.DB_Settings, "model_validate")
    mocker.patch.object(cli.AppSettings, "model_validate", return_value=SimpleNamespace(bcrypt_cost=4))
    return mocker.patch.object(cli, "create_admin_account", autospec=True)


def test_create_admin_uses_normalized_email_for_username(create_admin_cli, mocker):
    mocker.patch("builtins.input", return_value="Alice <alice@EXAMPLE.com>")
    mocker.patch.object(cli, "getpass", return_value="test-password")

    cli.main()

    create_admin_cli.assert_awaited_once()
    _, account, _ = create_admin_cli.await_args.args
    assert account.email == "alice@example.com"
    assert account.username == "alice"


def test_create_admin_rejects_invalid_email_before_password_prompt(create_admin_cli, mocker, capsys):
    mocker.patch("builtins.input", return_value="invalid-email")
    getpass = mocker.patch.object(cli, "getpass")

    with pytest.raises(SystemExit, match="2"):
        cli.main()

    assert "Enter a valid email address." in capsys.readouterr().err
    getpass.assert_not_called()
    create_admin_cli.assert_not_awaited()
