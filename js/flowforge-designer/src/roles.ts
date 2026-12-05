import type { DesignerPermissions } from "./Designer.js";

/** Role name to the permissions it grants, supplied by the host. */
export type RolePermissions = Record<string, DesignerPermissions>;

/** Read-only: no edits, no version bumps, simulation allowed. */
export const VIEWER: DesignerPermissions = { edit: false, manageVersions: false, simulate: true };

/**
 * Resolves a role to the flags the designer enforces. A role missing from the map,
 * or no role at all, gets the viewer permissions, so an unrecognised role can
 * never edit. Flags a role leaves out default to allowed for that role only when
 * the role is listed, so a host mapping must state each limit it wants.
 */
export const permissionsForRole = (
	roles: RolePermissions,
	role: string | undefined,
): DesignerPermissions => {
	if (role === undefined || !Object.prototype.hasOwnProperty.call(roles, role)) return VIEWER;
	return roles[role];
};
