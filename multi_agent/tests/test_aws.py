# The AWS setup (DynamoDB, S3, Parameter Store) on simulated AWS services: no account, no cost.
import os

import boto3
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from multi_agent import settings
from multi_agent.api import create_app

INTAKE = {"X-API-Key": settings.INTAKE_API_KEY}
OFFICER = {"X-API-Key": settings.OFFICER_API_KEY}


@pytest.fixture
def aws(monkeypatch):
    for k, v in {"AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_DEFAULT_REGION": "us-east-1"}.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("AWS_PROFILE", raising=False)
    with mock_aws():
        yield


@pytest.fixture
def aws_storage(aws, monkeypatch):
    # Same key layout as terraform/main.tf
    db = boto3.client("dynamodb")
    for table in ("cases", "borrowers"):
        db.create_table(
            TableName=table, BillingMode="PAY_PER_REQUEST",
            KeySchema=[{"AttributeName": "PK", "KeyType": "HASH"}, {"AttributeName": "SK", "KeyType": "RANGE"}],
            AttributeDefinitions=[{"AttributeName": k, "AttributeType": "S"} for k in ("PK", "SK")])
    boto3.client("s3").create_bucket(Bucket="cases-bucket")
    monkeypatch.setattr(settings, "CASES_TABLE", "cases")
    monkeypatch.setattr(settings, "BORROWERS_TABLE", "borrowers")
    monkeypatch.setattr(settings, "CASES_BUCKET", "cases-bucket")


def test_paused_case_survives_a_restart(aws_storage, make_system):
    with TestClient(create_app(lambda: make_system("approve"))) as client:
        r = client.post("/cases", json={"applicant_id": "APP-1003"}, headers=INTAKE).json()
        assert [p["name"] for p in r["pending"]] == ["submit_decision"]

    # A different Lambda instance answers the officer: everything must come from DynamoDB
    with TestClient(create_app(lambda: make_system("approve"))) as client:
        url = f"/cases/{r['case_id']}"
        r = client.post(f"{url}/decisions", headers=OFFICER, json={"decisions": [
            {"type": "edit", "edited_action": {"name": "submit_decision", "args": {
                "decision": "escalate", "justification": "Referred."}}}]}).json()
        r = client.post(f"{url}/decisions", headers=OFFICER, json={"decisions": [{"type": "approve"}]}).json()
        assert (r["status"], r["decision"]) == ("completed", "escalate")
        assert client.get(url, headers=OFFICER).json()["waiting_for_approval"] is False
    assert boto3.client("dynamodb").scan(TableName="borrowers")["Count"] == 1  # the borrower's file


def test_secrets_come_from_parameter_store(aws, monkeypatch):
    names = ("ANTHROPIC_API_KEY", "INTAKE_API_KEY", "OFFICER_API_KEY")
    for n in names:
        monkeypatch.setenv(n, "")
    ssm = boto3.client("ssm")
    for n in names[:2]:
        ssm.put_parameter(Name=f"/app/{n}", Value=f"secret-{n}", Type="SecureString")
    with pytest.raises(RuntimeError, match="OFFICER_API_KEY"):  # never start with a missing key
        settings.load_secrets("/app")
    ssm.put_parameter(Name="/app/OFFICER_API_KEY", Value="secret-OFFICER_API_KEY", Type="SecureString")
    settings.load_secrets("/app")
    assert all(os.environ[n] == f"secret-{n}" for n in names)
