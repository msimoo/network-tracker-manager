import os

import pytest

os.environ["ADNMS_DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["ADNMS_REDIS_URL"] = "redis://localhost:6379/15"
os.environ["ADNMS_CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["ADNMS_FIXTURE_MODE"] = "true"
# Keep tests independent of the developer's local .env file.
os.environ["ADNMS_SNMP_ENABLED"] = "false"
os.environ["ADNMS_WINRM_ENABLED"] = "false"
os.environ["ADNMS_AD_BULK_DISABLE_ENABLED"] = "false"
os.environ["ADNMS_AD_LDAP_HOST"] = ""
os.environ["ADNMS_AD_LOGIN_ENABLED"] = "false"
os.environ["ADNMS_AD_LDAP_ALLOW_INSECURE_LAN"] = "false"
# Never let the test suite reach the developer's real database through the
# owner-role connection.
os.environ.pop("ADNMS_MAINTENANCE_DATABASE_URL", None)


@pytest.fixture(autouse=True)
def reset_directory_state():
    from app.ad_directory import reset_directory

    reset_directory()
    yield
    reset_directory()
