"""The nightly chain runs on Fargate. Its mail credentials are in Secrets Manager, and the
read must not be reserved for Lambda: the daily evaluation exited 1 on that every night."""
from tradepro_strategies.cli import email_digest as M


def test_a_fargate_task_counts_as_a_cloud_host():
    assert M.in_the_cloud({"TRADEPRO_EMAIL_SECRET": "tradepro/email"})
    assert M.in_the_cloud({"ECS_CONTAINER_METADATA_URI_V4": "http://169.254.170.2/v4/x"})
    assert M.in_the_cloud({"AWS_LAMBDA_FUNCTION_NAME": "tradepro-jobs"})
    assert not M.in_the_cloud({})


def test_fargate_reads_the_secret(monkeypatch, tmp_path):
    import json
    import sys
    import types
    asked = []

    class _SM:
        def get_secret_value(self, SecretId):
            asked.append(SecretId)
            return {"SecretString": json.dumps({"smtp_host": "smtp.example", "smtp_user": "u", "smtp_password": "p",
                                                "from": "a@example", "to": "b@example"})}

    monkeypatch.setitem(sys.modules, "boto3", types.SimpleNamespace(client=lambda *a, **k: _SM()))
    monkeypatch.setattr(M, "CRED_PATH", tmp_path / "none.json")
    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME", raising=False)
    monkeypatch.setenv("TRADEPRO_EMAIL_SECRET", "tradepro/email")
    creds = M.resolve_smtp_creds()
    assert asked == ["tradepro/email"]
    assert creds["smtp_host"] == "smtp.example" and creds["to"] == "b@example"
