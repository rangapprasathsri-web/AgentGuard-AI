import React from 'react';
import { Key, RefreshCw, Copy, Trash2, X, Building2 } from 'lucide-react';

export function TenantKeysView({
  activeTenant,
  activeTenantId,
  onRotateKey,
  onRevokeKey,
  onOpenNewTenant,
}) {
  return (
    <div className="space-y-4">
      <div
        className="rounded-2xl border p-5 flex flex-wrap items-center justify-between gap-4"
        style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
      >
        <div>
          <h2 className="text-base font-semibold flex items-center gap-2" style={{ color: 'var(--ink)' }}>
            <Key className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" />
            <span>Tenant & API Key Administration</span>
          </h2>
          <p className="text-xs mt-1" style={{ color: 'var(--muted)' }}>
            Manage scoped gateway API keys, rotation, and tenant isolation for <span className="font-mono font-semibold">{activeTenantId}</span>.
          </p>
        </div>
        <button
          onClick={onOpenNewTenant}
          className="px-3.5 py-2 rounded-full text-xs font-medium bg-[#6938EF] hover:bg-[#5728D8] dark:bg-[#7C5CF5] text-white transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
        >
          + Register New Tenant
        </button>
      </div>

      {activeTenant ? (
        <div
          className="rounded-2xl border p-5 space-y-4"
          style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
        >
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 text-xs">
            <div className="p-3.5 rounded-xl border" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
              <div style={{ color: 'var(--muted)' }}>Tenant Name</div>
              <div className="font-semibold text-sm mt-1" style={{ color: 'var(--ink)' }}>{activeTenant.name}</div>
            </div>
            <div className="p-3.5 rounded-xl border" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
              <div style={{ color: 'var(--muted)' }}>Tenant ID</div>
              <div className="font-mono text-sm mt-1" style={{ color: 'var(--ink)' }}>{activeTenant.id}</div>
            </div>
            <div className="p-3.5 rounded-xl border" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
              <div style={{ color: 'var(--muted)' }}>Key Prefix</div>
              <div className="font-mono text-sm mt-1" style={{ color: 'var(--ink)' }}>{activeTenant.key_prefix || 'ag_live_...'}</div>
            </div>
          </div>

          <div className="flex flex-wrap gap-2.5 pt-2">
            <button
              onClick={() => onRotateKey(activeTenant.id)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full text-xs font-medium border hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
              style={{ borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
            >
              <RefreshCw className="w-3.5 h-3.5 text-[#6938EF] dark:text-[#7C5CF5]" />
              <span>Rotate API Key</span>
            </button>
            <button
              onClick={() => onRevokeKey(activeTenant.id)}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-full text-xs font-medium bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B] hover:opacity-90 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#C4001A]"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Revoke Active Key</span>
            </button>
          </div>
        </div>
      ) : (
        <div
          className="rounded-2xl border p-8 text-center text-xs"
          style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', color: 'var(--muted)' }}
        >
          Using default <span className="font-mono font-semibold">demo</span> sandbox tenant. Register a dedicated tenant to mint and rotate scoped API keys.
        </div>
      )}
    </div>
  );
}

export function NewTenantModal({ open, onClose, name, setName, website, setWebsite, onSubmit }) {
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-xs">
      <div
        className="w-full max-w-md rounded-3xl border p-6 shadow-2xl space-y-4"
        style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
      >
        <div className="flex items-center justify-between">
          <h3 className="text-base font-bold flex items-center gap-2">
            <Building2 className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" />
            <span>Register New Tenant</span>
          </h3>
          <button onClick={onClose} className="p-1 rounded-lg hover:bg-black/5 dark:hover:bg-white/5" aria-label="Close">
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={onSubmit} className="space-y-3 text-xs">
          <div>
            <label className="block font-medium mb-1">Organization / Tenant Name</label>
            <input
              type="text"
              required
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Acme Corp"
              className="w-full px-3 py-2 rounded-xl border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
              style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
            />
          </div>
          <div>
            <label className="block font-medium mb-1">Website URL (optional)</label>
            <input
              type="url"
              value={website}
              onChange={(e) => setWebsite(e.target.value)}
              placeholder="https://acme.example.com"
              className="w-full px-3 py-2 rounded-xl border focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
              style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 rounded-full border font-medium"
              style={{ borderColor: 'var(--border-strong)' }}
            >
              Cancel
            </button>
            <button
              type="submit"
              className="px-4 py-2 rounded-full bg-[#6938EF] hover:bg-[#5728D8] text-white font-medium"
            >
              Create Tenant
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}

export function RevealedKeyModal({ apiKey, onClose, onCopy }) {
  if (!apiKey) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-black/50 backdrop-blur-xs">
      <div
        className="w-full max-w-md rounded-3xl border p-6 shadow-2xl space-y-4"
        style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
      >
        <h3 className="text-base font-bold">Tenant API Key Generated</h3>
        <p className="text-xs" style={{ color: 'var(--muted)' }}>
          Copy this key now. For security (Invariant I14), it will not be shown again.
        </p>
        <div
          className="p-3 rounded-xl border font-mono text-xs break-all select-all"
          style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)' }}
        >
          {apiKey}
        </div>
        <div className="flex justify-end gap-2">
          <button
            onClick={() => onCopy(apiKey)}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-full bg-[#6938EF] hover:bg-[#5728D8] text-white text-xs font-medium"
          >
            <Copy className="w-3.5 h-3.5" /> Copy Key
          </button>
          <button
            onClick={onClose}
            className="px-4 py-2 rounded-full border text-xs font-medium"
            style={{ borderColor: 'var(--border-strong)' }}
          >
            Done
          </button>
        </div>
      </div>
    </div>
  );
}

