import { FormEvent, useCallback, useEffect, useState } from "react";
import {
  approveAdminUser,
  createAdminUser,
  fetchAdminPackages,
  fetchAdminUsers,
  resetAdminUserPassword,
  updateAdminUser,
} from "../api";
import { PackageInfo, UserInfo, UserRole, UserStatus } from "../types";

type ModalState =
  | null
  | { kind: "approve"; user: UserInfo }
  | { kind: "edit"; user: UserInfo }
  | { kind: "reset"; user: UserInfo }
  | { kind: "create" };

function validatePasswordClient(pw: string): string | null {
  if (pw.length < 8 || !/[A-Za-z]/.test(pw) || !/[0-9]/.test(pw)) {
    return "Password must be at least 8 characters and include a letter and a number.";
  }
  return null;
}

export default function AdminUsersPanel({ token }: { token: string }) {
  const [statusTab, setStatusTab] = useState<UserStatus>("pending");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [users, setUsers] = useState<UserInfo[]>([]);
  const [pendingCount, setPendingCount] = useState<number>(0);
  const [packages, setPackages] = useState<PackageInfo[]>([]);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [modal, setModal] = useState<ModalState>(null);
  const [submitting, setSubmitting] = useState<boolean>(false);
  const [modalError, setModalError] = useState<string | null>(null);

  // Shared modal form state
  const [formFullName, setFormFullName] = useState<string>("");
  const [formEmail, setFormEmail] = useState<string>("");
  const [formRole, setFormRole] = useState<UserRole>("engineer");
  const [formStatus, setFormStatus] = useState<UserStatus>("active");
  const [formPackages, setFormPackages] = useState<string[]>([]);
  const [formTempPassword, setFormTempPassword] = useState<string>("");

  const loadData = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [list, pendingList, pkgList] = await Promise.all([
        fetchAdminUsers(token, { status: statusTab, q: searchQuery }),
        fetchAdminUsers(token, { status: "pending" }),
        fetchAdminPackages(token),
      ]);
      setUsers(list);
      setPendingCount(pendingList.length);
      setPackages(pkgList);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load users");
    } finally {
      setLoading(false);
    }
  }, [token, statusTab, searchQuery]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  function togglePkg(code: string) {
    setFormPackages((prev) =>
      prev.includes(code) ? prev.filter((c) => c !== code) : [...prev, code]
    );
  }

  function openApprove(u: UserInfo) {
    setModalError(null);
    setFormRole(u.role);
    setFormPackages(u.packages.map((p) => p.code));
    setModal({ kind: "approve", user: u });
  }

  function openEdit(u: UserInfo) {
    setModalError(null);
    setFormFullName(u.full_name || u.email);
    setFormRole(u.role);
    setFormStatus(u.status);
    setFormPackages(u.packages.map((p) => p.code));
    setModal({ kind: "edit", user: u });
  }

  function openReset(u: UserInfo) {
    setModalError(null);
    setFormTempPassword("");
    setModal({ kind: "reset", user: u });
  }

  function openCreate() {
    setModalError(null);
    setFormFullName("");
    setFormEmail("");
    setFormRole("engineer");
    setFormPackages([]);
    setFormTempPassword("");
    setModal({ kind: "create" });
  }

  async function handleToggleDisable(u: UserInfo) {
    setError(null);
    try {
      const nextStatus: UserStatus = u.status === "disabled" ? "active" : "disabled";
      await updateAdminUser(token, u.id, { status: nextStatus });
      await loadData();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to update user status");
    }
  }

  async function handleModalSubmit(e: FormEvent) {
    e.preventDefault();
    if (!modal || submitting) return;
    setModalError(null);

    if (modal.kind === "create" || modal.kind === "reset") {
      const pwErr = validatePasswordClient(formTempPassword);
      if (pwErr) {
        setModalError(pwErr);
        return;
      }
    }

    setSubmitting(true);
    try {
      if (modal.kind === "approve") {
        await approveAdminUser(token, modal.user.id, {
          role: formRole,
          packages: formPackages,
        });
      } else if (modal.kind === "edit") {
        await updateAdminUser(token, modal.user.id, {
          full_name: formFullName.trim(),
          role: formRole,
          packages: formPackages,
          status: formStatus,
        });
      } else if (modal.kind === "reset") {
        await resetAdminUserPassword(token, modal.user.id, formTempPassword);
      } else if (modal.kind === "create") {
        await createAdminUser(token, {
          full_name: formFullName.trim(),
          email: formEmail.trim(),
          role: formRole,
          packages: formPackages,
          temporary_password: formTempPassword,
        });
      }
      setModal(null);
      await loadData();
    } catch (err) {
      setModalError(err instanceof Error ? err.message : "Action failed");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="flex flex-col gap-4 max-w-6xl w-full mx-auto min-w-0">
      <section className="card">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 mb-4">
          <div className="min-w-0">
            <h3 className="text-base font-bold text-slate-900 dark:text-slate-100 m-0">
              User Management
            </h3>
            <p className="muted text-xs m-0 mt-0.5">
              Approve pending registrations, assign roles/packages, and manage passwords.
            </p>
          </div>
          <button type="button" className="btn-primary shrink-0" onClick={openCreate}>
            Add user
          </button>
        </div>

        <div className="flex flex-col md:flex-row md:items-center justify-between gap-3 mb-4">
          <div className="flex items-center gap-1.5 overflow-x-auto" role="tablist">
            {(["pending", "active", "disabled"] as UserStatus[]).map((st) => {
              const active = statusTab === st;
              const label =
                st === "pending" ? "Pending" : st === "active" ? "Active" : "Disabled";
              return (
                <button
                  key={st}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => setStatusTab(st)}
                  className={`min-h-[44px] md:min-h-[36px] px-3 py-1.5 rounded-lg text-sm font-semibold inline-flex items-center gap-2 whitespace-nowrap shrink-0 cursor-pointer transition-colors ${
                    active
                      ? "bg-blue-700 text-white dark:bg-blue-600"
                      : "bg-slate-100 text-slate-800 hover:bg-slate-200 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                  }`}
                >
                  <span>{label}</span>
                  {st === "pending" && (
                    <span
                      aria-label={`${pendingCount} pending users`}
                      className={`inline-flex items-center justify-center min-w-[20px] px-1.5 py-0.5 rounded-full text-xs font-bold ${
                        active
                          ? "bg-white text-blue-800"
                          : pendingCount > 0
                          ? "bg-amber-200 text-amber-950 dark:bg-amber-900 dark:text-amber-200"
                          : "bg-slate-200 text-slate-700 dark:bg-slate-700 dark:text-slate-300"
                      }`}
                    >
                      {pendingCount}
                    </span>
                  )}
                </button>
              );
            })}
          </div>

          <div className="w-full md:w-72">
            <input
              type="search"
              aria-label="Search users"
              className="input-field"
              placeholder="Search name or email..."
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
          </div>
        </div>

        {error && (
          <div
            className="mb-4 rounded-lg border border-red-300 bg-red-50 dark:bg-red-950/40 dark:border-red-800 p-3"
            role="alert"
          >
            <p className="error m-0">{error}</p>
          </div>
        )}

        {loading ? (
          <div className="flex items-center justify-center gap-3 py-8">
            <div className="spinner" aria-label="Loading users" />
            <span className="muted">Loading users...</span>
          </div>
        ) : users.length === 0 ? (
          <p className="muted text-center py-6">
            No {statusTab} users{searchQuery.trim() ? ` matching "${searchQuery.trim()}"` : ""}.
          </p>
        ) : (
          <div className="overflow-x-auto max-w-full">
            <table className="data-table block md:table w-full md:text-xs lg:text-sm">
              <thead className="hidden md:table-header-group">
                <tr>
                  <th>Name / Email</th>
                  <th>Role</th>
                  <th>Packages</th>
                  <th>Status</th>
                  <th>Last Login</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody className="flex flex-col gap-3 md:table-row-group">
                {users.map((u) => (
                  <tr
                    key={u.id}
                    className="flex flex-col gap-2 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/50 p-3.5 md:table-row md:rounded-none md:border-0 md:bg-transparent md:dark:bg-transparent md:p-0"
                  >
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800">
                      <div className="font-semibold text-slate-900 dark:text-slate-100 break-words">
                        {u.full_name || "—"}
                      </div>
                      <div className="text-xs text-slate-600 dark:text-slate-400 break-all">
                        {u.email}
                      </div>
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 whitespace-nowrap">
                      <span className="md:hidden font-semibold text-slate-600 dark:text-slate-400 mr-1.5 text-xs">
                        Role:
                      </span>
                      {u.role}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800">
                      <span className="md:hidden font-semibold text-slate-600 dark:text-slate-400 mr-1.5 text-xs">
                        Packages:
                      </span>
                      {u.packages.length > 0 ? u.packages.map((p) => p.code).join(", ") : "All / None"}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800">
                      <span
                        className={`status-pill ${
                          u.status === "active"
                            ? "ready"
                            : u.status === "pending"
                            ? "queued"
                            : "failed"
                        }`}
                      >
                        {u.status}
                      </span>
                      {u.must_change_password && (
                        <span className="ml-1.5 text-[11px] font-semibold text-amber-800 dark:text-amber-300">
                          (Temp PW)
                        </span>
                      )}
                    </td>
                    <td className="block md:table-cell !p-0 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800 whitespace-nowrap text-xs text-slate-600 dark:text-slate-400">
                      <span className="md:hidden font-semibold mr-1.5">Last login:</span>
                      {u.last_login_at ? new Date(u.last_login_at).toLocaleString() : "Never"}
                    </td>
                    <td className="block md:table-cell !p-0 pt-1 md:!px-2 md:!py-2 lg:!px-3 lg:!py-2.5 !border-0 md:!border-b md:!border-slate-200 dark:md:!border-slate-800">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {u.status === "pending" && (
                          <button
                            type="button"
                            className="btn-primary flex-1 md:flex-none whitespace-nowrap"
                            onClick={() => openApprove(u)}
                          >
                            Approve
                          </button>
                        )}
                        {u.status !== "pending" && (
                          <>
                            <button
                              type="button"
                              className="btn-secondary flex-1 md:flex-none whitespace-nowrap"
                              onClick={() => openEdit(u)}
                            >
                              Edit
                            </button>
                            <button
                              type="button"
                              className="btn-secondary flex-1 md:flex-none whitespace-nowrap"
                              onClick={() => openReset(u)}
                            >
                              Reset password
                            </button>
                          </>
                        )}
                        <button
                          type="button"
                          className={`${
                            u.status === "disabled" ? "btn-primary" : "btn-danger"
                          } flex-1 md:flex-none whitespace-nowrap`}
                          onClick={() => handleToggleDisable(u)}
                        >
                          {u.status === "disabled" ? "Enable" : "Disable"}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {modal && (
        <div
          className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4"
          role="dialog"
          aria-modal="true"
        >
          <div className="card w-full max-w-md shadow-xl max-h-[90dvh] overflow-y-auto">
            <h4 className="text-base font-bold text-slate-900 dark:text-slate-100 mb-3">
              {modal.kind === "approve" && `Approve ${modal.user.email}`}
              {modal.kind === "edit" && `Edit ${modal.user.email}`}
              {modal.kind === "reset" && `Reset Password for ${modal.user.email}`}
              {modal.kind === "create" && "Add New User"}
            </h4>

            <form onSubmit={handleModalSubmit} className="flex flex-col gap-3">
              {(modal.kind === "create" || modal.kind === "edit") && (
                <label className="field-label">
                  Full Name
                  <input
                    type="text"
                    className="input-field"
                    value={formFullName}
                    onChange={(e) => setFormFullName(e.target.value)}
                    required
                  />
                </label>
              )}

              {modal.kind === "create" && (
                <label className="field-label">
                  Email
                  <input
                    type="email"
                    className="input-field"
                    value={formEmail}
                    onChange={(e) => setFormEmail(e.target.value)}
                    required
                  />
                </label>
              )}

              {(modal.kind === "approve" || modal.kind === "edit" || modal.kind === "create") && (
                <>
                  <label className="field-label">
                    Role
                    <select
                      className="input-field"
                      value={formRole}
                      onChange={(e) => setFormRole(e.target.value as UserRole)}
                    >
                      <option value="engineer">engineer</option>
                      <option value="head_office">head_office</option>
                      <option value="admin">admin</option>
                    </select>
                  </label>

                  <div className="flex flex-col gap-1.5">
                    <span className="text-sm font-semibold text-slate-800 dark:text-slate-200">
                      Assigned Packages
                    </span>
                    <div className="flex flex-wrap gap-2">
                      {packages.map((pkg) => {
                        const checked = formPackages.includes(pkg.code);
                        return (
                          <label
                            key={pkg.id}
                            className="inline-flex items-center gap-2 px-3 py-2 min-h-[44px] md:min-h-[36px] rounded-lg border border-slate-300 dark:border-slate-700 bg-slate-50 dark:bg-slate-950 text-sm cursor-pointer"
                          >
                            <input
                              type="checkbox"
                              checked={checked}
                              onChange={() => togglePkg(pkg.code)}
                            />
                            <span>{pkg.code}</span>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                </>
              )}

              {modal.kind === "edit" && (
                <label className="field-label">
                  Status
                  <select
                    className="input-field"
                    value={formStatus}
                    onChange={(e) => setFormStatus(e.target.value as UserStatus)}
                  >
                    <option value="active">active</option>
                    <option value="pending">pending</option>
                    <option value="disabled">disabled</option>
                  </select>
                </label>
              )}

              {(modal.kind === "create" || modal.kind === "reset") && (
                <label className="field-label">
                  Temporary Password
                  <input
                    type="password"
                    className="input-field"
                    placeholder="Min 8 chars with letter & number"
                    value={formTempPassword}
                    onChange={(e) => setFormTempPassword(e.target.value)}
                    required
                  />
                </label>
              )}

              {modalError && (
                <p className="error m-0" role="alert">
                  {modalError}
                </p>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={() => setModal(null)}
                  disabled={submitting}
                >
                  Cancel
                </button>
                <button type="submit" className="btn-primary" disabled={submitting}>
                  {submitting
                    ? "Saving..."
                    : modal.kind === "approve"
                    ? "Approve & Activate"
                    : modal.kind === "reset"
                    ? "Set Temporary Password"
                    : modal.kind === "create"
                    ? "Create User"
                    : "Save Changes"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
