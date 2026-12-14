import { Lock, Mail, ShieldCheck, User as UserIcon } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "../../app/AuthContext";
import { ApiError } from "../../lib/api";

function extractErrorMessage(err: unknown): string {
  if (err instanceof ApiError) {
    if (err.details && err.details.length > 0 && err.details[0].msg) {
      return err.details[0].msg;
    }
    return err.message;
  }
  return "Unable to reach the NEXUS AI backend.";
}

export function LoginPage() {
  const { login } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await login(email, password);
      navigate("/");
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-neutral-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-2xl border border-neutral-200 bg-white p-8 shadow-2xl">
        <div className="flex items-center gap-3 mb-6">
          <div className="h-10 w-10 rounded-xl bg-red-50 border border-red-200 flex items-center justify-center text-red-600">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-semibold text-neutral-900">Sign in to NEXUS AI</h1>
            <p className="text-xs text-neutral-500">Secure DevOps & Infrastructure Control Plane</p>
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="login-email" className="block text-xs font-medium text-neutral-700 mb-1.5">
              Email Address
            </label>
            <div className="relative">
              <Mail className="h-4 w-4 text-neutral-500 absolute left-3 top-3" />
              <input
                id="login-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="operator@nexus.dev"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 pl-9 pr-3 py-2.5 text-sm text-neutral-900 placeholder:text-neutral-500 focus:border-red-600 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="login-password" className="block text-xs font-medium text-neutral-700 mb-1.5">
              Password
            </label>
            <div className="relative">
              <Lock className="h-4 w-4 text-neutral-500 absolute left-3 top-3" />
              <input
                id="login-password"
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 pl-9 pr-3 py-2.5 text-sm text-neutral-900 placeholder:text-neutral-500 focus:border-red-600 focus:outline-none"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-red-600 hover:bg-red-700 disabled:opacity-60 text-neutral-900 font-semibold py-2.5 text-sm transition-colors cursor-pointer"
          >
            {submitting ? "Authenticating..." : "Sign In"}
          </button>
        </form>

        <p className="mt-6 text-center text-xs text-neutral-500">
          Need an operator account?{" "}
          <Link to="/register" className="text-red-600 hover:text-red-600 font-medium">
            Create account
          </Link>
        </p>
      </div>
    </div>
  );
}

export function RegisterPage() {
  const { register } = useAuth();
  const navigate = useNavigate();
  const [fullName, setFullName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(e: FormEvent) {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      await register(email, fullName, password);
      navigate("/");
    } catch (err) {
      setError(extractErrorMessage(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="min-h-screen bg-neutral-50 flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-2xl border border-neutral-200 bg-white p-8 shadow-2xl">
        <div className="flex items-center gap-3 mb-6">
          <div className="h-10 w-10 rounded-xl bg-red-50 border border-red-200 flex items-center justify-center text-red-600">
            <ShieldCheck className="h-6 w-6" />
          </div>
          <div>
            <h1 className="text-xl font-semibold text-neutral-900">Create NEXUS AI Account</h1>
            <p className="text-xs text-neutral-500">Argon2id hashed identity & rotating sessions</p>
          </div>
        </div>

        {error && (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-red-200 bg-red-50 px-3.5 py-2.5 text-sm text-red-800"
          >
            {error}
          </div>
        )}

        <form onSubmit={handleSubmit} className="space-y-4">
          <div>
            <label htmlFor="reg-name" className="block text-xs font-medium text-neutral-700 mb-1.5">
              Full Name
            </label>
            <div className="relative">
              <UserIcon className="h-4 w-4 text-neutral-500 absolute left-3 top-3" />
              <input
                id="reg-name"
                type="text"
                required
                minLength={2}
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                placeholder="Sriram DevOps"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 pl-9 pr-3 py-2.5 text-sm text-neutral-900 placeholder:text-neutral-500 focus:border-red-600 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="reg-email" className="block text-xs font-medium text-neutral-700 mb-1.5">
              Work Email
            </label>
            <div className="relative">
              <Mail className="h-4 w-4 text-neutral-500 absolute left-3 top-3" />
              <input
                id="reg-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="operator@nexus.dev"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 pl-9 pr-3 py-2.5 text-sm text-neutral-900 placeholder:text-neutral-500 focus:border-red-600 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label htmlFor="reg-password" className="block text-xs font-medium text-neutral-700 mb-1.5">
              Password (10+ chars, upper, lower, digit)
            </label>
            <div className="relative">
              <Lock className="h-4 w-4 text-neutral-500 absolute left-3 top-3" />
              <input
                id="reg-password"
                type="password"
                required
                minLength={10}
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                placeholder="••••••••••••"
                className="w-full rounded-lg border border-neutral-300 bg-neutral-50 pl-9 pr-3 py-2.5 text-sm text-neutral-900 placeholder:text-neutral-500 focus:border-red-600 focus:outline-none"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-red-600 hover:bg-red-700 disabled:opacity-60 text-neutral-900 font-semibold py-2.5 text-sm transition-colors cursor-pointer"
          >
            {submitting ? "Creating Account..." : "Create Account"}
          </button>
        </form>

        <p className="mt-6 text-center text-xs text-neutral-500">
          Already registered?{" "}
          <Link to="/login" className="text-red-600 hover:text-red-600 font-medium">
            Sign in
          </Link>
        </p>
      </div>
    </div>
  );
}
