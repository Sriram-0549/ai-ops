import { useState, type FormEvent } from "react";
import { useAuth } from "../../app/AuthContext";
import { ApiError, userApi } from "../../lib/api";

export function ProfilePage() {
  const { user, refreshUser } = useAuth();
  const [fullName, setFullName] = useState(user?.full_name ?? "");
  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setStatusMessage(null);
    setErrorMessage(null);
    setSaving(true);
    try {
      const payload: {
        full_name?: string;
        current_password?: string;
        new_password?: string;
      } = {};

      if (fullName.trim() !== user?.full_name) {
        payload.full_name = fullName.trim();
      }
      if (newPassword) {
        payload.current_password = currentPassword;
        payload.new_password = newPassword;
      }

      await userApi.updateMe(payload);
      await refreshUser();
      setCurrentPassword("");
      setNewPassword("");
      setStatusMessage("Profile updated securely.");
    } catch (err) {
      if (err instanceof ApiError) {
        setErrorMessage(err.message);
      } else {
        setErrorMessage("Failed to update profile.");
      }
    } finally {
      setSaving(false);
    }
  }

  return (
    <div className="max-w-2xl space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-neutral-900">Identity & Session Settings</h1>
        <p className="text-sm text-neutral-500 mt-1">
          Manage your operator profile and Argon2id credentials.
        </p>
      </div>

      <div className="rounded-xl border border-neutral-200 bg-white p-6 space-y-5">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 text-xs border-b border-neutral-200 pb-4">
          <div>
            <div className="text-neutral-500">User ID</div>
            <div className="font-mono text-neutral-800 mt-1 break-all">{user?.id}</div>
          </div>
          <div>
            <div className="text-neutral-500">Email</div>
            <div className="text-neutral-800 mt-1">{user?.email}</div>
          </div>
        </div>

        {statusMessage && (
          <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-3.5 py-2.5 text-sm text-emerald-800">
            {statusMessage}
          </div>
        )}
        {errorMessage && (
          <div className="rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800">
            {errorMessage}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="profile-name" className="block text-xs font-medium text-neutral-700 mb-1.5">
              Full Name
            </label>
            <input
              id="profile-name"
              type="text"
              required
              minLength={2}
              value={fullName}
              onChange={(e) => setFullName(e.target.value)}
              className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
            />
          </div>

          <div className="pt-2 border-t border-neutral-200">
            <h2 className="text-sm font-medium text-neutral-900 mb-3">Change Password (Optional)</h2>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="cur-pw" className="block text-xs font-medium text-neutral-700 mb-1.5">
                  Current Password
                </label>
                <input
                  id="cur-pw"
                  type="password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                  className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
                />
              </div>
              <div>
                <label htmlFor="new-pw" className="block text-xs font-medium text-neutral-700 mb-1.5">
                  New Password
                </label>
                <input
                  id="new-pw"
                  type="password"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                  placeholder="10+ chars, upper/lower/digit"
                  className="w-full rounded-lg border border-neutral-300 bg-neutral-50 px-3 py-2 text-sm text-neutral-900 focus:border-red-600 focus:outline-none"
                />
              </div>
            </div>
          </div>

          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-red-600 hover:bg-red-700 disabled:opacity-60 text-neutral-900 font-semibold px-4 py-2 text-sm transition-colors cursor-pointer"
          >
            {saving ? "Saving..." : "Save Changes"}
          </button>
        </form>
      </div>
    </div>
  );
}
