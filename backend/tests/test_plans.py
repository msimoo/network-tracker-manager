from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient

from app.ad_directory import get_directory
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models import AdOperation, AuditEvent, AuthSession, ChangePlan, PlanResult

client = TestClient(app)

ALICE = "00000000-0000-0000-0000-000000000201"
BOB = "00000000-0000-0000-0000-000000000202"
DAVE = "00000000-0000-0000-0000-000000000203"
SERVICE = "00000000-0000-0000-0000-000000000204"
ERIN = "00000000-0000-0000-0000-000000000205"
CAROL = "00000000-0000-0000-0000-000000000401"


def setup_module() -> None:
    Base.metadata.create_all(engine)


def teardown_module() -> None:
    Base.metadata.drop_all(engine)


def setup_function() -> None:
    client.cookies.clear()
    with SessionLocal() as session:
        session.query(PlanResult).delete()
        session.query(ChangePlan).delete()
        session.query(AuditEvent).delete()
        session.query(AdOperation).delete()
        session.query(AuthSession).delete()
        session.commit()


@pytest.fixture(autouse=True)
def bulk_disable_enabled(monkeypatch):
    monkeypatch.setattr("app.plans.settings.ad_bulk_disable_enabled", True)


def authenticate(
    role: str = "platform_admin",
    scopes: list[str] | None = None,
    subject: str = "fixture-user",
    display_name: str = "Fixture User",
) -> str:
    response = client.post(
        "/api/v1/auth/dev-session",
        json={
            "subject": subject,
            "display_name": display_name,
            "role": role,
            "scopes": scopes if scopes is not None else ["ou:pilot"],
        },
    )
    assert response.status_code == 200
    return response.json()["csrf_token"]


def candidates(**params) -> dict:
    response = client.get("/api/v1/ad/stale-candidates", params=params)
    assert response.status_code == 200
    return response.json()


def create_plan(csrf: str, target_ids: list[str], cutoff_days: int = 90):
    return client.post(
        "/api/v1/plans",
        json={"action": "ad.disable", "target_ids": target_ids, "cutoff_days": cutoff_days},
        headers={"X-CSRF-Token": csrf},
    )


def test_classifies_candidates_with_the_timestamp_margin() -> None:
    authenticate()

    body = candidates()

    assert body["cutoff_days"] == 90
    assert body["margin_days"] == 14
    by_name = {item["name"]: item for item in body["items"]}
    assert by_name["Alice Helpdesk Test"]["status"] == "candidate"
    assert by_name["Alice Helpdesk Test"]["days_inactive"] >= 104
    assert by_name["Dave Finance"]["status"] == "candidate"
    assert by_name["Bob Warehouse"]["status"] == "excluded"
    assert by_name["Bob Warehouse"]["reason"] == "recently_active"
    assert by_name["svc-backup"]["reason"] == "service_account"
    assert by_name["Erin Temp"]["status"] == "manual_review"
    assert by_name["Erin Temp"]["reason"] == "no_logon_timestamp"
    assert "Carol Legacy" not in by_name


def test_just_below_the_margin_is_not_a_candidate() -> None:
    authenticate()

    body = candidates(days=115)

    by_name = {item["name"]: item for item in body["items"]}
    assert by_name["Dave Finance"]["status"] == "excluded"
    assert by_name["Dave Finance"]["reason"] == "recently_active"
    assert by_name["Alice Helpdesk Test"]["status"] == "candidate"


def test_explicitly_protected_accounts_are_excluded(monkeypatch) -> None:
    monkeypatch.setattr("app.stale.settings.ad_protected_accounts", ["Dave Finance"])
    authenticate()

    body = candidates()

    dave = next(item for item in body["items"] if item["name"] == "Dave Finance")
    assert dave["status"] == "excluded"
    assert dave["reason"] == "explicitly_protected"


def test_candidate_list_reports_whether_disabling_is_available(monkeypatch) -> None:
    authenticate()
    assert candidates()["can_disable"] is True

    monkeypatch.setattr("app.plans.settings.ad_bulk_disable_enabled", False)
    assert candidates()["can_disable"] is False


def test_helpdesk_can_read_candidates_but_cannot_create_a_plan() -> None:
    csrf = authenticate(role="helpdesk")
    assert candidates()["can_disable"] is False

    response = create_plan(csrf, [ALICE])

    assert response.status_code == 403
    assert response.json() == {"detail": "Permission denied"}


def test_plan_keeps_excluded_targets_with_reasons() -> None:
    csrf = authenticate()

    response = create_plan(csrf, [ALICE, BOB, SERVICE])

    assert response.status_code == 201
    body = response.json()
    assert [target["id"] for target in body["accepted"]] == [ALICE]
    excluded = {target["id"]: target["reason"] for target in body["excluded"]}
    assert excluded == {BOB: "recently_active", SERVICE: "service_account"}
    assert body["state"] == "draft"
    assert len(body["digest"]) == 64


def test_plan_rejects_a_batch_with_no_qualifying_target() -> None:
    csrf = authenticate()

    response = create_plan(csrf, [BOB])

    assert response.status_code == 422
    assert response.json() == {"detail": "No target qualifies for this plan"}


def test_plan_rejects_targets_outside_scope() -> None:
    csrf = authenticate()

    response = create_plan(csrf, [CAROL])

    assert response.status_code == 422


def test_plan_is_capped(monkeypatch) -> None:
    monkeypatch.setattr("app.plans.settings.plan_max_targets", 1)
    csrf = authenticate()

    response = create_plan(csrf, [ALICE, DAVE])

    assert response.status_code == 422
    assert "at most 1" in response.json()["detail"]


def test_requester_cannot_approve_their_own_plan() -> None:
    csrf = authenticate()
    plan = create_plan(csrf, [ALICE]).json()
    client.post(
        f"/api/v1/plans/{plan['id']}/submit",
        headers={"X-CSRF-Token": csrf},
    )

    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"digest": plan["digest"]},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Approval must come from a different operator"}


def test_approval_binds_to_the_reviewed_digest() -> None:
    requester = authenticate()
    plan = create_plan(requester, [ALICE]).json()
    client.post(f"/api/v1/plans/{plan['id']}/submit", headers={"X-CSRF-Token": requester})
    approver = authenticate(subject="fixture-approver", display_name="A. Approver")

    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"digest": "0" * 64},
        headers={"X-CSRF-Token": approver},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Plan changed since review"}


def test_expired_plan_cannot_be_approved() -> None:
    requester = authenticate()
    plan = create_plan(requester, [ALICE]).json()
    client.post(f"/api/v1/plans/{plan['id']}/submit", headers={"X-CSRF-Token": requester})
    with SessionLocal() as session:
        row = session.get(ChangePlan, plan["id"])
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        session.commit()
    approver = authenticate(subject="fixture-approver")

    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"digest": plan["digest"]},
        headers={"X-CSRF-Token": approver},
    )

    assert response.status_code == 409
    assert response.json() == {"detail": "Plan expired before approval"}
    with SessionLocal() as session:
        assert session.get(ChangePlan, plan["id"]).state == "expired"


def test_approved_plan_disables_targets_and_records_results() -> None:
    requester = authenticate()
    plan = create_plan(requester, [ALICE, DAVE]).json()
    client.post(f"/api/v1/plans/{plan['id']}/submit", headers={"X-CSRF-Token": requester})
    approver = authenticate(subject="fixture-approver", display_name="A. Approver")

    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"digest": plan["digest"]},
        headers={"X-CSRF-Token": approver},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["state"] == "succeeded"
    assert body["result_summary"] == {"disabled": 2, "skipped": 0, "failed": 0}
    assert {result["target_id"] for result in body["results"]} == {ALICE, DAVE}
    assert all(result["outcome"] == "disabled" for result in body["results"])
    assert get_directory().get(ALICE).enabled is False
    assert get_directory().get(DAVE).enabled is False

    with SessionLocal() as session:
        actions = [event.action for event in session.query(AuditEvent).order_by(AuditEvent.created_at)]
    assert "plan.create" in actions
    assert "plan.submit" in actions
    assert "plan.approve" in actions
    assert actions.count("ad.user.disable") == 2


def test_execution_skips_a_target_that_changed_after_review() -> None:
    requester = authenticate()
    plan = create_plan(requester, [ALICE, DAVE]).json()
    client.post(f"/api/v1/plans/{plan['id']}/submit", headers={"X-CSRF-Token": requester})
    get_directory().disable(get_directory().get(ALICE))
    approver = authenticate(subject="fixture-approver")

    response = client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"digest": plan["digest"]},
        headers={"X-CSRF-Token": approver},
    )

    body = response.json()
    assert body["result_summary"] == {"disabled": 1, "skipped": 1, "failed": 0}
    outcomes = {result["target_id"]: (result["outcome"], result["detail_code"]) for result in body["results"]}
    assert outcomes[ALICE] == ("skipped", "already_disabled")
    assert outcomes[DAVE] == ("disabled", None)


def test_job_view_matches_the_plan_view() -> None:
    requester = authenticate()
    plan = create_plan(requester, [ALICE]).json()
    client.post(f"/api/v1/plans/{plan['id']}/submit", headers={"X-CSRF-Token": requester})
    approver = authenticate(subject="fixture-approver")
    client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"digest": plan["digest"]},
        headers={"X-CSRF-Token": approver},
    )

    job = client.get(f"/api/v1/jobs/{plan['id']}")

    assert job.status_code == 200
    assert job.json()["state"] == "succeeded"
    assert len(job.json()["results"]) == 1


def test_disabled_account_can_be_reenabled_with_an_audited_operation() -> None:
    requester = authenticate()
    plan = create_plan(requester, [ALICE]).json()
    client.post(f"/api/v1/plans/{plan['id']}/submit", headers={"X-CSRF-Token": requester})
    approver = authenticate(subject="fixture-approver")
    client.post(
        f"/api/v1/plans/{plan['id']}/approve",
        json={"digest": plan["digest"]},
        headers={"X-CSRF-Token": approver},
    )
    csrf = authenticate(role="helpdesk")

    response = client.post(
        f"/api/v1/ad/users/{ALICE}/enable",
        json={"request_key": "enable-alice-0001"},
        headers={"X-CSRF-Token": csrf},
    )
    again = client.post(
        f"/api/v1/ad/users/{ALICE}/enable",
        json={"request_key": "enable-alice-0002"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200
    assert response.json()["outcome"] == "succeeded"
    assert again.json()["detail_code"] == "already_enabled"
    assert get_directory().get(ALICE).enabled is True


def test_bulk_disable_is_refused_when_the_feature_flag_is_off(monkeypatch) -> None:
    monkeypatch.setattr("app.plans.settings.ad_bulk_disable_enabled", False)
    csrf = authenticate()

    response = create_plan(csrf, [ALICE])

    assert response.status_code == 503
    assert response.json() == {"detail": "Bulk account disabling is disabled"}
