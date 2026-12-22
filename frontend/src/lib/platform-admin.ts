/** Where a platform admin lands, and is sent back to from any organisation's page. */
export const ADMIN_HOME = "/admin";

/** Platform admins belong to no organisation: the admin panel and their own account are the
 * only signed-in pages for them. Takes a path, with or without a query. */
export function isPlatformAdminPath(path: string): boolean {
  const pathname = path.replace(/[?#].*$/, "");
  return pathname === ADMIN_HOME || pathname.startsWith(`${ADMIN_HOME}/`) || pathname === "/account";
}
