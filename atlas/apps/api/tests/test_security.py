from __future__ import annotations

import pytest

from app.security import (
    Principal,
    Role,
    Permission,
    ROLE_PERMISSIONS,
    hash_password,
    verify_password,
    has_permission,
    require,
    assert_same_tenant,
    can_approve,
    TenantAccessError,
    PermissionDenied,
)


class TestHashPassword:
    def test_hash_then_verify_true(self) -> None:
        pw = "correct-horse-battery-staple-123"
        encoded = hash_password(pw)
        assert verify_password(pw, encoded) is True

    def test_wrong_password_false(self) -> None:
        pw = "correct-horse-battery-staple-123"
        encoded = hash_password(pw)
        assert verify_password("wrong-password", encoded) is False

    def test_malformed_encoded_string_false_no_exception(self) -> None:
        assert verify_password("anything", "not-a-valid-encoded-string") is False
        assert verify_password("anything", "scrypt$invalid") is False
        assert verify_password("anything", "") is False
        assert verify_password("anything", "scrypt$16384$8$1$invalid_base64$hash") is False

    def test_two_hashes_of_same_password_differ_due_to_salt(self) -> None:
        pw = "same-password-for-both-hashes-123"
        h1 = hash_password(pw)
        h2 = hash_password(pw)
        assert h1 != h2
        assert verify_password(pw, h1) is True
        assert verify_password(pw, h2) is True

    def test_short_password_raises_value_error(self) -> None:
        with pytest.raises(ValueError):
            hash_password("short")
        with pytest.raises(ValueError):
            hash_password("12345678901")  # 11 chars
        # Exactly 12 chars should work
        encoded = hash_password("123456789012")
        assert verify_password("123456789012", encoded) is True


class TestRoleAndPermissionEnums:
    def test_role_enum_values(self) -> None:
        assert Role.planner == "planner"
        assert Role.approver == "approver"
        assert Role.analyst == "analyst"
        assert Role.viewer == "viewer"
        assert Role.admin == "admin"

    def test_permission_enum_values(self) -> None:
        assert Permission.import_data == "import_data"
        assert Permission.run_forecast == "run_forecast"
        assert Permission.view == "view"
        assert Permission.edit_plan == "edit_plan"
        assert Permission.override_line == "override_line"
        assert Permission.approve_plan == "approve_plan"
        assert Permission.export_plan == "export_plan"
        assert Permission.manage_settings == "manage_settings"


class TestRolePermissionsMapping:
    def test_viewer_permissions(self) -> None:
        perms = ROLE_PERMISSIONS[Role.viewer]
        assert perms == {Permission.view}
        assert Permission.run_forecast not in perms

    def test_analyst_permissions(self) -> None:
        perms = ROLE_PERMISSIONS[Role.analyst]
        assert perms == {Permission.view, Permission.run_forecast}

    def test_planner_permissions(self) -> None:
        perms = ROLE_PERMISSIONS[Role.planner]
        expected = {
            Permission.view,
            Permission.import_data,
            Permission.run_forecast,
            Permission.edit_plan,
            Permission.override_line,
            Permission.export_plan,
        }
        assert perms == expected
        assert Permission.approve_plan not in perms
        assert Permission.manage_settings not in perms

    def test_approver_permissions(self) -> None:
        perms = ROLE_PERMISSIONS[Role.approver]
        expected = {Permission.view, Permission.approve_plan, Permission.export_plan}
        assert perms == expected

    def test_admin_permissions(self) -> None:
        perms = ROLE_PERMISSIONS[Role.admin]
        assert perms == set(Permission)


class TestHasPermission:
    def test_viewer_cannot_run_forecast(self) -> None:
        assert has_permission(Role.viewer, Permission.run_forecast) is False
        assert has_permission(Role.viewer, Permission.view) is True

    def test_planner_cannot_approve_plan(self) -> None:
        assert has_permission(Role.planner, Permission.approve_plan) is False
        assert has_permission(Role.planner, Permission.edit_plan) is True

    def test_approver_can_approve_plan(self) -> None:
        assert has_permission(Role.approver, Permission.approve_plan) is True
        assert has_permission(Role.approver, Permission.edit_plan) is False

    def test_admin_has_every_permission(self) -> None:
        for perm in Permission:
            assert has_permission(Role.admin, perm) is True


class TestRequire:
    def test_require_raises_permission_denied_when_missing(self) -> None:
        principal = Principal(user_id=1, tenant_id=10, role=Role.viewer)
        with pytest.raises(PermissionDenied):
            require(principal, Permission.run_forecast)

    def test_require_passes_when_permitted(self) -> None:
        principal = Principal(user_id=1, tenant_id=10, role=Role.planner)
        require(principal, Permission.edit_plan)  # Should not raise


class TestAssertSameTenant:
    def test_raises_tenant_access_error_on_mismatch(self) -> None:
        principal = Principal(user_id=1, tenant_id=10, role=Role.planner)
        with pytest.raises(TenantAccessError):
            assert_same_tenant(principal, 999)

    def test_passes_on_match(self) -> None:
        principal = Principal(user_id=1, tenant_id=10, role=Role.planner)
        assert_same_tenant(principal, 10)  # Should not raise


class TestCanApprove:
    def test_self_approval_refused_for_planner(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.planner)
        assert can_approve(principal, plan_created_by_user_id=42) is False

    def test_self_approval_refused_for_approver(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.approver)
        assert can_approve(principal, plan_created_by_user_id=42) is False

    def test_self_approval_refused_for_admin(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.admin)
        assert can_approve(principal, plan_created_by_user_id=42) is False

    def test_approver_can_approve_others_plan(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.approver)
        assert can_approve(principal, plan_created_by_user_id=99) is True

    def test_admin_can_approve_others_plan(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.admin)
        assert can_approve(principal, plan_created_by_user_id=99) is True

    def test_planner_cannot_approve_others_plan(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.planner)
        assert can_approve(principal, plan_created_by_user_id=99) is False

    def test_viewer_cannot_approve(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.viewer)
        assert can_approve(principal, plan_created_by_user_id=99) is False

    def test_analyst_cannot_approve(self) -> None:
        principal = Principal(user_id=42, tenant_id=10, role=Role.analyst)
        assert can_approve(principal, plan_created_by_user_id=99) is False
