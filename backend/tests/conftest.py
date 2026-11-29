import os

os.environ["ADNMS_DATABASE_URL"] = "sqlite+pysqlite:///:memory:"
os.environ["ADNMS_REDIS_URL"] = "redis://localhost:6379/15"
os.environ["ADNMS_CELERY_TASK_ALWAYS_EAGER"] = "true"
os.environ["ADNMS_FIXTURE_MODE"] = "true"

