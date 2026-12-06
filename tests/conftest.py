import os
import tempfile
import uuid
from pathlib import Path

# Тестовая БД, чтобы не трогать рабочие данные.
_TEST_DB = Path(tempfile.gettempdir()) / f"tpc-test-{uuid.uuid4().hex}.db"
os.environ["TPC_DB_URL"] = f"sqlite:///{_TEST_DB}"
