import React, { useState } from 'react';
import {
  Menu, Building2, Plus, Sun, Moon, LogOut, User, ShieldCheck, ShieldAlert, Sparkles
} from 'lucide-react';
import { useTheme } from '../context/ThemeContext';

export default function TopBar({
  tenants = [],
  activeTenantId,
  onSelectTenant,
  onOpenNewTenant,
  auditStatus = 'INTACT',
  user,
  demoMode = false,
  onSignOut,
  onOpenMobileNav,
}) {
  const { theme, toggleTheme } = useTheme();
  const [profileOpen, setProfileOpen] = useState(false);

  return (
    <header
      className="h-14 px-4 sm:px-6 flex items-center justify-between gap-3 shrink-0 sticky top-0 z-30 backdrop-blur-md"
      style={{
        backgroundColor: 'var(--card)',
        borderBottom: '1px solid var(--border)',
      }}
    >
      {/* Left: Mobile menu + Tenant Selector */}
      <div className="flex items-center gap-2.5 min-w-0">
        <button
          onClick={onOpenMobileNav}
          className="lg:hidden p-2 rounded-lg hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
          style={{ color: 'var(--ink)' }}
          aria-label="Open navigation"
        >
          <Menu className="w-4 h-4" />
        </button>

        <div className="flex items-center gap-1.5 min-w-0">
          <Building2 className="w-3.5 h-3.5 shrink-0 text-[#6938EF] dark:text-[#7C5CF5]" />
          <select
            aria-label="Active Tenant"
            value={activeTenantId}
            onChange={(e) => onSelectTenant(e.target.value)}
            className="text-xs font-medium rounded-lg px-2.5 py-1.5 border max-w-[160px] sm:max-w-[220px] truncate focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
            style={{
              backgroundColor: 'var(--surface)',
              borderColor: 'var(--border-strong)',
              color: 'var(--ink)',
            }}
          >
            {tenants.length === 0 ? (
              <option value="demo">demo (Sandbox)</option>
            ) : (
              tenants.map((t) => (
                <option key={t.id} value={t.id}>
                  {t.name || t.id}
                </option>
              ))
            )}
          </select>

          <button
            onClick={onOpenNewTenant}
            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-full text-xs font-medium bg-[#6938EF] hover:bg-[#5728D8] dark:bg-[#7C5CF5] dark:hover:bg-[#6938EF] text-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
          >
            <Plus className="w-3 h-3" />
            <span className="hidden sm:inline">New Tenant</span>
          </button>
        </div>
      </div>

      {/* Right: Audit Chain Pill + Theme Toggle + Profile */}
      <div className="flex items-center gap-2 sm:gap-3">
        {demoMode && (
          <span className="hidden md:inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[11px] font-semibold bg-[#F3EFFE] dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#C4B5FD]">
            <Sparkles className="w-3 h-3" /> Demo Mode
          </span>
        )}

        <div
          className={`hidden sm:inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-[11px] font-semibold ${
            auditStatus === 'INTACT'
              ? 'bg-[#E9F7EE] dark:bg-[#10261A] text-[#1E7B34] dark:text-[#4ADE80]'
              : 'bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B]'
          }`}
          title="HMAC-SHA256 Audit Chain Status"
        >
          {auditStatus === 'INTACT' ? (
            <ShieldCheck className="w-3.5 h-3.5" />
          ) : (
            <ShieldAlert className="w-3.5 h-3.5" />
          )}
          <span>Chain: {auditStatus}</span>
        </div>

        <button
          onClick={toggleTheme}
          className="p-2 rounded-full border hover:bg-black/5 dark:hover:bg-white/5 transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
          style={{
            borderColor: 'var(--border-strong)',
            color: 'var(--ink)',
          }}
          title={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}
          aria-label="Toggle color theme"
        >
          {theme === 'dark' ? <Sun className="w-3.5 h-3.5" /> : <Moon className="w-3.5 h-3.5" />}
        </button>

        {/* Owner Profile Menu */}
        <div className="relative">
          <button
            onClick={() => setProfileOpen((o) => !o)}
            className="flex items-center gap-2 px-2.5 py-1.5 rounded-full border text-xs font-medium hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
            style={{
              borderColor: 'var(--border-strong)',
              color: 'var(--ink)',
            }}
          >
            <User className="w-3.5 h-3.5 text-[#6938EF] dark:text-[#7C5CF5]" />
            <span className="hidden md:inline max-w-[120px] truncate">
              {demoMode ? 'Judge Reviewer' : user?.email || 'Owner'}
            </span>
          </button>

          {profileOpen && (
            <div
              className="absolute right-0 mt-2 w-56 rounded-2xl border p-2 shadow-xl z-50 text-xs"
              style={{
                backgroundColor: 'var(--card)',
                borderColor: 'var(--border-strong)',
                color: 'var(--ink)',
              }}
            >
              <div className="px-2.5 py-2 border-b" style={{ borderColor: 'var(--border)' }}>
                <div className="font-semibold truncate">
                  {demoMode ? 'Interactive Demo Session' : user?.email || 'Authenticated Owner'}
                </div>
                <div className="text-[11px] mt-0.5" style={{ color: 'var(--muted)' }}>
                  {demoMode ? 'No-setup judge sandbox' : user?.emailVerified ? 'Verified owner' : 'Email unverified'}
                </div>
              </div>
              <button
                onClick={() => {
                  setProfileOpen(false);
                  onSignOut();
                }}
                className="w-full mt-1 flex items-center gap-2 px-2.5 py-2 rounded-xl text-left text-[#C4001A] dark:text-[#FF6B6B] hover:bg-[#FFECEE] dark:hover:bg-[#2E1416] font-medium"
              >
                <LogOut className="w-3.5 h-3.5" />
                <span>{demoMode ? 'Exit Demo / Sign In' : 'Sign Out'}</span>
              </button>
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

