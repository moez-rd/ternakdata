"""Settings rules that guard the secret: where it may be sent, and how."""

import ssl

import pytest

from ternakdata_connectors.base import Settings
from ternakdata_connectors.mysql.models import MysqlSettings
from ternakdata_connectors.postgres.models import PostgresSettings
from ternakdata_connectors.rest_api.models import RestApiSettings

SQL = {"host": "db.example.com", "port": 5432, "database": "shop", "user": "reader"}


@pytest.mark.parametrize("model", [PostgresSettings, MysqlSettings])
def test_a_password_stays_with_its_server_and_user(model: type[Settings]) -> None:
    old = model.model_validate(SQL)

    assert model.model_validate(SQL | {"database": "other"}).keeps_secret(old)
    for change in [{"host": "evil.example.com"}, {"port": 6543}, {"user": "admin"}]:
        assert not model.model_validate(SQL | change).keeps_secret(old), change


def test_a_rest_secret_stays_with_its_servers() -> None:
    old = RestApiSettings.model_validate(
        {"base_url": "https://api.example.com/v1", "auth": {"type": "bearer"}}
    )

    same = {"base_url": "https://API.example.com/v2", "auth": {"type": "bearer"}}
    assert RestApiSettings.model_validate(same).keeps_secret(old)
    for new in [
        {"base_url": "https://evil.example.com/v1", "auth": {"type": "bearer"}},
        {"base_url": "http://api.example.com/v1", "auth": {"type": "bearer"}},
        {"base_url": "https://api.example.com:8443/v1", "auth": {"type": "bearer"}},
        {"base_url": "https://api.example.com/v1", "auth": {"type": "basic", "username": "u"}},
    ]:
        assert not RestApiSettings.model_validate(new).keeps_secret(old), new


def test_an_oauth2_client_secret_stays_with_its_token_url() -> None:
    def settings(token_url: str) -> RestApiSettings:
        auth = {"type": "oauth2_client_credentials", "token_url": token_url, "client_id": "c"}
        return RestApiSettings.model_validate({"base_url": "https://api.example.com", "auth": auth})

    old = settings("https://auth.example.com/token")

    assert settings("https://auth.example.com/token").keeps_secret(old)
    assert not settings("https://evil.example.com/token").keeps_secret(old)


def test_mysql_verify_full_checks_the_certificate_and_the_host_name() -> None:
    args = MysqlSettings.model_validate(SQL | {"tls": "verify-full"}).connect_args()

    context = args["ssl"]
    assert isinstance(context, ssl.SSLContext)
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
