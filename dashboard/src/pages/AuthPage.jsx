import React, { useState, useEffect } from 'react';
import { useAuth } from '../context/AuthContext';
import { useTheme } from '../context/ThemeContext';
import { Shield, AlertCircle, CheckCircle2, Sparkles, Sun, Moon } from 'lucide-react';

export const AuthPage = ({ onSuccess, onLaunchDemo }) => {
  const {
    user,
    signIn,
    signUp,
    signInWithGoogle,
    sendReset,
    isConfigured,
    configError,
  } = useAuth();
  const { theme, toggleTheme } = useTheme();

  const [tab, setTab] = useState('signin');
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [error, setError] = useState(null);
  const [notice, setNotice] = useState(null);
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (user && onSuccess) {
      onSuccess();
    }
  }, [user, onSuccess]);

  const validate = () => {
    if (!email || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
      setError('Enter a valid email address.');
      return false;
    }
    if (tab !== 'forgot' && (!password || password.length < 6)) {
      setError('Use at least 6 characters for your password.');
      return false;
    }
    return true;
  };

  const handleEmailSubmit = async (e) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!validate()) return;
    setSubmitting(true);

    if (tab === 'signin') {
      const res = await signIn(email, password);
      setSubmitting(false);
      if (!res.success) setError(res.error || 'Sign-in failed.');
      else if (onSuccess) onSuccess();
    } else if (tab === 'signup') {
      const res = await signUp(email, password);
      setSubmitting(false);
      if (!res.success) setError(res.error || 'Sign-up failed.');
      else setNotice('Account created! Check your inbox to verify your email.');
    } else if (tab === 'forgot') {
      const res = await sendReset(email);
      setSubmitting(false);
      if (!res.success) setError(res.error || 'Password reset failed.');
      else setNotice('If there is an account with that email, a password reset link has been sent.');
    }
  };

  const handleGoogleSubmit = async () => {
    setError(null);
    setNotice(null);
    setSubmitting(true);
    const res = await signInWithGoogle();
    setSubmitting(false);
    if (!res.success) setError(res.error || 'Google sign-in failed.');
    else if (onSuccess) onSuccess();
  };

  return (
    <div
      className="relative flex min-h-screen flex-col items-center justify-center px-6 py-12 transition-colors"
      style={{ backgroundColor: 'var(--bg)', color: 'var(--ink)' }}
    >
      <button
        onClick={toggleTheme}
        aria-label="Toggle color theme"
        className="absolute top-5 right-5 p-2.5 rounded-full border hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
        style={{ borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
      >
        {theme === 'dark' ? <Sun className="w-4 h-4" /> : <Moon className="w-4 h-4" />}
      </button>

      <div className="w-full max-w-[420px]">
        {/* Brand Header */}
        <div className="mb-7 flex flex-col items-center text-center">
          <div className="flex h-12 w-12 items-center justify-center rounded-2xl bg-[#6938EF]/15 dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#7C5CF5] mb-3 shadow-sm">
            <Shield className="h-6 w-6 stroke-[2.2]" />
          </div>
          <h1 className="text-xl font-bold tracking-tight">AgentGuard AI</h1>
          <p className="mt-1 text-xs" style={{ color: 'var(--muted)' }}>
            Execution governance, inference control plane &amp; tenant keys
          </p>
        </div>

        {/* Zero-Friction Judge Demo CTA */}
        {onLaunchDemo && (
          <button
            type="button"
            onClick={onLaunchDemo}
            className="mb-5 flex w-full items-center justify-center gap-2 rounded-full border px-4 py-2.5 text-xs font-semibold transition-all hover:-translate-y-0.5 bg-[#F3EFFE] dark:bg-[#7C5CF5]/15 text-[#6938EF] dark:text-[#C4B5FD] border-[#6938EF]/25 dark:border-[#7C5CF5]/35 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
          >
            <Sparkles className="w-3.5 h-3.5" />
            <span>Launch Interactive Demo (No Setup)</span>
          </button>
        )}

        {!isConfigured && (
          <div className="mb-5 rounded-2xl border border-[#8A4B00]/25 bg-[#FFF6E8] dark:bg-[#2B2110] p-4 text-xs leading-relaxed text-[#8A4B00] dark:text-[#FBBF24]">
            <div className="flex items-start gap-2.5">
              <AlertCircle size={16} className="shrink-0 mt-0.5" />
              <div>
                <p className="font-semibold">Firebase configuration required for owner sign-in</p>
                <p className="mt-1 opacity-85">
                  {configError || 'Use "Launch Interactive Demo (No Setup)" above to explore the dashboard immediately.'}
                </p>
              </div>
            </div>
          </div>
        )}

        {notice && (
          <div className="mb-5 flex items-start gap-3 rounded-2xl border border-[#1E7B34]/25 bg-[#E9F7EE] dark:bg-[#10261A] p-4 text-xs text-[#1E7B34] dark:text-[#4ADE80]">
            <CheckCircle2 size={16} className="shrink-0 mt-0.5" />
            <span>{notice}</span>
          </div>
        )}

        {error && (
          <div className="mb-5 flex items-start gap-3 rounded-2xl border border-[#C4001A]/25 bg-[#FFECEE] dark:bg-[#2E1416] p-4 text-xs text-[#C4001A] dark:text-[#FF6B6B]">
            <AlertCircle size={16} className="shrink-0 mt-0.5" />
            <span>{error}</span>
          </div>
        )}

        <div
          className="rounded-[24px] p-7 border"
          style={{
            backgroundColor: 'var(--card)',
            borderColor: 'var(--border)',
            boxShadow: 'var(--shadow-card)',
          }}
        >
          {tab !== 'forgot' && (
            <div
              className="mb-6 flex rounded-full p-1 border"
              style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}
            >
              <button
                type="button"
                onClick={() => { setTab('signin'); setError(null); setNotice(null); }}
                className={`flex-1 rounded-full py-2 text-xs font-semibold transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF] ${
                  tab === 'signin'
                    ? 'bg-[#6938EF] dark:bg-[#7C5CF5] text-white shadow-sm'
                    : 'opacity-70 hover:opacity-100'
                }`}
              >
                Sign in
              </button>
              <button
                type="button"
                onClick={() => { setTab('signup'); setError(null); setNotice(null); }}
                className={`flex-1 rounded-full py-2 text-xs font-semibold transition-all focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF] ${
                  tab === 'signup'
                    ? 'bg-[#6938EF] dark:bg-[#7C5CF5] text-white shadow-sm'
                    : 'opacity-70 hover:opacity-100'
                }`}
              >
                Create account
              </button>
            </div>
          )}

          {tab === 'forgot' && (
            <div className="mb-6">
              <h2 className="text-base font-bold">Reset password</h2>
              <p className="mt-1 text-xs" style={{ color: 'var(--muted)' }}>
                Enter your email address to receive password reset instructions.
              </p>
            </div>
          )}

          {tab !== 'forgot' && (
            <>
              <button
                type="button"
                onClick={handleGoogleSubmit}
                disabled={submitting}
                className="flex h-11 w-full items-center justify-center gap-3 rounded-xl border text-xs font-medium transition-colors hover:bg-black/5 dark:hover:bg-white/5 disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
                style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)' }}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" aria-hidden="true">
                  <path fill="#4285F4" d="M22.56 12.25c0-.78-.07-1.53-.2-2.25H12v4.26h5.92c-.26 1.37-1.04 2.53-2.21 3.31v2.77h3.57c2.08-1.92 3.28-4.74 3.28-8.09z" />
                  <path fill="#34A853" d="M12 23c2.97 0 5.46-.98 7.28-2.66l-3.57-2.77c-.98.66-2.23 1.06-3.71 1.06-2.86 0-5.29-1.93-6.16-4.53H2.18v2.84C3.99 20.53 7.7 23 12 23z" />
                  <path fill="#FBBC05" d="M5.84 14.09c-.22-.66-.35-1.36-.35-2.09s.13-1.43.35-2.09V7.06H2.18C1.43 8.55 1 10.22 1 12s.43 3.45 1.18 4.94l2.85-2.22.81-.63z" />
                  <path fill="#EA4335" d="M12 5.38c1.62 0 3.06.56 4.21 1.64l3.15-3.15C17.45 2.09 14.97 1 12 1 7.7 1 3.99 3.47 2.18 7.06l3.66 2.84c.87-2.6 3.3-4.52 6.16-4.52z" />
                </svg>
                Continue with Google
              </button>

              <div className="relative my-5 text-center text-[11px]" style={{ color: 'var(--muted)' }}>
                <div className="absolute inset-0 flex items-center">
                  <div className="w-full border-t" style={{ borderColor: 'var(--border)' }} />
                </div>
                <span className="relative px-3" style={{ backgroundColor: 'var(--card)' }}>or with email</span>
              </div>
            </>
          )}

          <form onSubmit={handleEmailSubmit} className="space-y-4">
            <div>
              <label htmlFor="dash-auth-email" className="block text-[11px] font-semibold uppercase tracking-wider mb-1" style={{ color: 'var(--muted)' }}>
                Email
              </label>
              <input
                id="dash-auth-email"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="owner@company.com"
                required
                className="h-10 w-full rounded-xl border px-3 text-xs outline-none transition-colors focus:border-[#6938EF] focus-visible:ring-2 focus-visible:ring-[#6938EF]"
                style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
              />
            </div>

            {tab !== 'forgot' && (
              <div>
                <div className="flex items-center justify-between mb-1">
                  <label htmlFor="dash-auth-pass" className="block text-[11px] font-semibold uppercase tracking-wider" style={{ color: 'var(--muted)' }}>
                    Password
                  </label>
                  {tab === 'signin' && (
                    <button
                      type="button"
                      onClick={() => { setTab('forgot'); setError(null); setNotice(null); }}
                      className="text-[11px] text-[#6938EF] dark:text-[#7C5CF5] hover:underline"
                    >
                      Forgot password?
                    </button>
                  )}
                </div>
                <input
                  id="dash-auth-pass"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  required
                  className="h-10 w-full rounded-xl border px-3 text-xs outline-none transition-colors focus:border-[#6938EF] focus-visible:ring-2 focus-visible:ring-[#6938EF]"
                  style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
                />
              </div>
            )}

            <button
              type="submit"
              disabled={submitting}
              className="mt-2 flex h-10 w-full items-center justify-center rounded-full bg-[#6938EF] hover:bg-[#5728D8] dark:bg-[#7C5CF5] dark:hover:bg-[#6938EF] text-xs font-semibold text-white transition-all disabled:opacity-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
            >
              {submitting
                ? 'Processing...'
                : tab === 'signin'
                ? 'Sign in to Dashboard'
                : tab === 'signup'
                ? 'Create Owner Account'
                : 'Send Reset Link'}
            </button>

            {tab === 'forgot' && (
              <button
                type="button"
                onClick={() => { setTab('signin'); setError(null); setNotice(null); }}
                className="w-full text-center text-xs pt-1 hover:underline"
                style={{ color: 'var(--muted)' }}
              >
                Back to sign in
              </button>
            )}
          </form>
        </div>
      </div>
    </div>
  );
};

export default AuthPage;
