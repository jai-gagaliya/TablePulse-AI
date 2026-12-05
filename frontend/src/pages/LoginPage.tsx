import React, { useEffect, useState } from 'react';
import { Eye, EyeOff, ShieldCheck } from 'lucide-react';
import { api } from '../api/client';
import { useApp } from '../context/AppContext';
import type { BootstrapStatus } from '../types';

export function LoginPage() {
  const { setSession } = useApp();
  const [bootstrap, setBootstrap] = useState<BootstrapStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showPass, setShowPass] = useState(false);

  // Login fields
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');

  // First-time setup fields
  const [restaurantName, setRestaurantName] = useState('Harborview Bistro');
  const [adminName, setAdminName] = useState('');
  const [adminEmail, setAdminEmail] = useState('');
  const [adminPassword, setAdminPassword] = useState('');
  const [recName, setRecName] = useState('Front Desk Host');
  const [recEmail, setRecEmail] = useState('');
  const [recPassword, setRecPassword] = useState('');

  useEffect(() => {
    api
      .bootstrapStatus()
      .then(setBootstrap)
      .catch(() => setBootstrap({ initialized: true, restaurant_name: null, demo_mode_active: false }))
      .finally(() => setLoading(false));
  }, []);

  const handleLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.login(email.trim(), password);
      setSession(res.access_token, res.user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Sign in failed');
    } finally {
      setSubmitting(false);
    }
  };

  const handleSetup = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const res = await api.setup({
        restaurant_name: restaurantName.trim(),
        admin_name: adminName.trim(),
        admin_email: adminEmail.trim(),
        admin_password: adminPassword,
        receptionist_name: recName.trim() || undefined,
        receptionist_email: recEmail.trim() || undefined,
        receptionist_password: recPassword || undefined,
      });
      setSession(res.access_token, res.user);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Initial setup failed');
    } finally {
      setSubmitting(false);
    }
  };

  if (loading) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
        Loading workspace...
      </div>
    );
  }

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-10">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-7 shadow-sm">
        <div className="mb-6 flex items-center gap-3">
          <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-slate-900 text-sm font-bold text-white">
            TP
          </div>
          <div>
            <h1 className="text-lg font-semibold text-slate-900">TablePulse AI</h1>
            <p className="text-xs text-slate-500">
              {bootstrap?.initialized
                ? `Sign in to ${bootstrap.restaurant_name || 'your restaurant dashboard'}`
                : 'Initial Restaurant Workspace Setup'}
            </p>
          </div>
        </div>

        {error && (
          <div role="alert" className="mb-4 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700">
            {error}
          </div>
        )}

        {bootstrap?.initialized ? (
          <form onSubmit={handleLogin} className="space-y-4">
            <div>
              <label htmlFor="login-email" className="block text-xs font-medium text-slate-700">
                Work Email
              </label>
              <input
                id="login-email"
                name="email"
                type="email"
                required
                autoComplete="username"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2.5 text-sm text-slate-900"
                placeholder="you@restaurant.com"
              />
            </div>

            <div>
              <label htmlFor="login-password" className="block text-xs font-medium text-slate-700">
                Password
              </label>
              <div className="relative mt-1">
                <input
                  id="login-password"
                  name="password"
                  type={showPass ? 'text' : 'password'}
                  required
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2.5 pr-10 text-sm text-slate-900"
                />
                <button
                  type="button"
                  aria-pressed={showPass}
                  aria-label={showPass ? 'Hide password' : 'Show password'}
                  onClick={() => setShowPass((v) => !v)}
                  className="absolute inset-y-0 right-2 flex items-center px-1.5 text-slate-400 hover:text-slate-700"
                >
                  {showPass ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting ? 'Signing in...' : 'Sign In'}
            </button>
          </form>
        ) : (
          <form onSubmit={handleSetup} className="space-y-4">
            <div className="rounded-lg border border-blue-100 bg-blue-50/70 p-3 text-xs text-blue-800">
              Create your restaurant administrator account to initialize this workspace. No default passwords are hardcoded.
            </div>

            <div>
              <label htmlFor="setup-rest" className="block text-xs font-medium text-slate-700">
                Restaurant Name
              </label>
              <input
                id="setup-rest"
                type="text"
                required
                value={restaurantName}
                onChange={(e) => setRestaurantName(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <label htmlFor="setup-admin-name" className="block text-xs font-medium text-slate-700">
                  Admin Full Name
                </label>
                <input
                  id="setup-admin-name"
                  type="text"
                  required
                  autoComplete="name"
                  value={adminName}
                  onChange={(e) => setAdminName(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
              <div>
                <label htmlFor="setup-admin-email" className="block text-xs font-medium text-slate-700">
                  Admin Email
                </label>
                <input
                  id="setup-admin-email"
                  type="email"
                  required
                  autoComplete="email"
                  value={adminEmail}
                  onChange={(e) => setAdminEmail(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                />
              </div>
            </div>

            <div>
              <label htmlFor="setup-admin-pw" className="block text-xs font-medium text-slate-700">
                Admin Password (min 6 characters)
              </label>
              <input
                id="setup-admin-pw"
                type="password"
                required
                minLength={6}
                autoComplete="new-password"
                value={adminPassword}
                onChange={(e) => setAdminPassword(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              />
            </div>

            <fieldset className="space-y-3 rounded-xl border border-slate-200 p-3.5">
              <legend className="px-1 text-xs font-medium text-slate-600">
                Optional Receptionist Account
              </legend>
              <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                <input
                  type="text"
                  placeholder="Host Name"
                  value={recName}
                  onChange={(e) => setRecName(e.target.value)}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
                <input
                  type="email"
                  placeholder="host@restaurant.com"
                  value={recEmail}
                  onChange={(e) => setRecEmail(e.target.value)}
                  className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              </div>
              {recEmail.trim() && (
                <input
                  type="password"
                  minLength={6}
                  required
                  placeholder="Receptionist Password (min 6 chars)"
                  value={recPassword}
                  onChange={(e) => setRecPassword(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-1.5 text-xs"
                />
              )}
            </fieldset>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-800 disabled:opacity-50"
            >
              {submitting ? 'Creating Workspace...' : 'Initialize Workspace'}
            </button>
          </form>
        )}

        <div className="mt-6 flex items-center justify-center gap-1.5 text-[11px] text-slate-400">
          <ShieldCheck className="h-3.5 w-3.5" />
          Encrypted camera credentials • Privacy-preserving occupancy detection
        </div>
      </div>
    </div>
  );
}
