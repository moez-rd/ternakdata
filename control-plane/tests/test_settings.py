import pytest

from control_plane.settings import Settings

ADDRESSES = (
    "DATABASE_URL",
    "LAKEKEEPER_URL",
    "S3_ENDPOINT",
    "S3_ACCESS_KEY",
    "S3_SECRET_KEY",
    "SPARK_CONNECT_URL",
)


@pytest.fixture(autouse=True)
def no_addresses(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ADDRESSES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("SECRETS_ENCRYPTION_KEY", "k" * 40)


def test_on_the_host_addresses_come_from_the_root_env_parts(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CONTROL_PLANE_DB_PASSWORD", "pass/word")
    monkeypatch.setenv("POSTGRES_PORT", "6000")
    monkeypatch.setenv("CONTROL_PLANE_S3_ACCESS_KEY", "ternakdata-control-plane")
    monkeypatch.setenv("CONTROL_PLANE_S3_SECRET_KEY", "secret")

    settings = Settings(_env_file=None)

    assert (
        settings.database_url
        == "postgresql+asyncpg://ternakdata:pass%2Fword@127.0.0.1:6000/ternakdata"
    )
    assert settings.lakekeeper_url == "http://127.0.0.1:8181"
    assert settings.lakekeeper_url_internal == "http://lakekeeper:8181"
    assert settings.s3_endpoint == "http://127.0.0.1:9000"
    assert settings.s3_endpoint_internal == "http://rustfs:9000"
    assert settings.s3_access_key == "ternakdata-control-plane"
    assert settings.s3_secret_key.get_secret_value() == "secret"
    assert settings.spark_connect_url == "sc://127.0.0.1:15002"


def test_given_addresses_are_kept(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://ternakdata:x@postgres:5432/ternakdata")
    monkeypatch.setenv("LAKEKEEPER_URL", "http://lakekeeper:8181")
    monkeypatch.setenv("S3_ENDPOINT", "http://rustfs:9000")
    monkeypatch.setenv("S3_ACCESS_KEY", "key")
    monkeypatch.setenv("S3_SECRET_KEY", "secret")
    monkeypatch.setenv("SPARK_CONNECT_URL", "sc://spark-connect:15002")

    settings = Settings(_env_file=None)

    assert settings.database_url == "postgresql+asyncpg://ternakdata:x@postgres:5432/ternakdata"
    assert settings.lakekeeper_url_internal is None
    assert settings.s3_endpoint_internal is None


def test_upload_sizes_take_units_and_fit_in_parts(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTROL_PLANE_S3_ACCESS_KEY", "key")
    monkeypatch.setenv("CONTROL_PLANE_S3_SECRET_KEY", "secret")
    monkeypatch.setenv("VOLUME_MAX_FILE_SIZE", "1GiB")
    monkeypatch.setenv("VOLUME_PART_SIZE", "8MiB")

    settings = Settings(_env_file=None)

    assert (settings.volume_max_file_size, settings.volume_part_size) == (2**30, 8 * 2**20)
    for name, value in [("VOLUME_PART_SIZE", "1MiB"), ("VOLUME_MAX_FILE_SIZE", "100GiB")]:
        monkeypatch.setenv(name, value)
        with pytest.raises(ValueError, match="(?i)volume"):
            Settings(_env_file=None)
        monkeypatch.setenv(name, {"VOLUME_PART_SIZE": "8MiB"}.get(name, "1GiB"))


def test_the_version_is_the_images_or_local(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CONTROL_PLANE_S3_ACCESS_KEY", "key")
    monkeypatch.setenv("CONTROL_PLANE_S3_SECRET_KEY", "secret")
    monkeypatch.delenv("TERNAKDATA_VERSION", raising=False)
    assert Settings(_env_file=None).ternakdata_version == "local"

    monkeypatch.setenv("TERNAKDATA_VERSION", "sha-b0ec1a0")
    assert Settings(_env_file=None).ternakdata_version == "sha-b0ec1a0"
