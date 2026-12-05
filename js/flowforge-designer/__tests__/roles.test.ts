import { describe, expect, it } from "vitest";

import { VIEWER, permissionsForRole } from "../src/roles.js";

const roles = {
	editor: { edit: true, manageVersions: false, simulate: true },
	admin: { edit: true, manageVersions: true, simulate: true },
};

describe("permissionsForRole", () => {
	it("returns the listed role's permissions", () => {
		expect(permissionsForRole(roles, "editor")).toEqual({ edit: true, manageVersions: false, simulate: true });
		expect(permissionsForRole(roles, "admin").manageVersions).toBe(true);
	});

	it("gives viewer permissions to a missing, unknown, or inherited role name", () => {
		expect(permissionsForRole(roles, undefined)).toEqual(VIEWER);
		expect(permissionsForRole(roles, "auditor")).toEqual(VIEWER);
		expect(permissionsForRole(roles, "toString")).toEqual(VIEWER);
	});
});
