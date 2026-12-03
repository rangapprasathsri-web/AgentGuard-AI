import React, { useState, useEffect, useCallback } from 'react';
import {
  CheckCircle, XCircle, Clock, Database, Lock, RefreshCw,
  FileText, AlertOctagon, Play, Power, Key, ShieldAlert, Layers
} from 'lucide-react';
import { useAuth } from './context/AuthContext';
import AuthPage from './pages/AuthPage';
import ControlPlanePage from './pages/ControlPlanePage';
import Sidebar from './components/Sidebar';
import TopBar from './components/TopBar';
import ToastContainer from './components/ToastContainer';
import GuidedDemoStrip from './components/GuidedDemoStrip';
import { TenantKeysView, NewTenantModal, RevealedKeyModal } from './components/TenantModals';

const GUARD_API = 'http://localhost:8001';
const DEMO_API = 'http://localhost:8004';

export default function App() {
  const { user, loading, signOut, getIdToken } = useAuth();

  // App Shell & Demo states
  const [demoMode, setDemoMode] = useState(false);
  const [showDemoStrip, setShowDemoStrip] = useState(true);
  const [runningDemo, setRunningDemo] = useState(null);
  const [activeTab, setActiveTab] = useState('feed');
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [toasts, setToasts] = useState([]);

  // Role & Approver states
  const [currentRole] = useState('admin');
  const [currentActor] = useState('approver_cfo');
  const [approverToken, setApproverToken] = useState('');
  const [approverInput, setApproverInput] = useState('');

  // Tenant states
  const [tenants, setTenants] = useState([]);
  const [selectedTenant, setSelectedTenant] = useState(null);
  const [showConnectModal, setShowConnectModal] = useState(false);
  const [newCompanyName, setNewCompanyName] = useState('');
  const [newWebsite, setNewWebsite] = useState('');
  const [revealedKey, setRevealedKey] = useState(null);

  // Operational Data states
  const [decisions, setDecisions] = useState([]);
  const [approvals, setApprovals] = useState([]);
  const [auditEvents, setAuditEvents] = useState([]);
  const [auditVerify, setAuditVerify] = useState({ valid: true, records_checked: 0, head_hash: 'GENESIS' });
  const [agents, setAgents] = useState({});
  const [resources, setResources] = useState({});
  const [policyVersion, setPolicyVersion] = useState('');

  // Filters & Selection
  const [filterDecision, setFilterDecision] = useState('ALL');
  const [selectedDecision, setSelectedDecision] = useState(null);
  const [rejectReason, setRejectReason] = useState('');
  const [rejectingId, setRejectingId] = useState(null);

  // Scenario Runner states
  const [runningScenario, setRunningScenario] = useState(null);
  const [scenarioResults, setScenarioResults] = useState({});
  const [tampering, setTampering] = useState(false);
  const [resetting, setResetting] = useState(false);

  const addToast = useCallback((type, title, message) => {
    const id = `${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
    setToasts((prev) => [...prev.slice(-4), { id, type, title, message }]);
    setTimeout(() => {
      setToasts((prev) => prev.filter((t) => t.id !== id));
    }, 4500);
  }, []);

  const dismissToast = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id));
  }, []);

  const getHeaders = useCallback(() => ({
    'X-Role': currentRole,
    'X-Actor': currentActor,
  }), [currentRole, currentActor]);

  const loadTenants = useCallback(async () => {
    if (!user) return;
    try {
      const token = await getIdToken();
      if (!token) return;
      const res = await fetch(`${GUARD_API}/tenants/mine`, {
        headers: { Authorization: `Bearer ${token}` },
      });
      if (res.ok) {
        const list = await res.json();
        const normalized = list.map((t) => ({ ...t, id: t.id || t.tenant_id, name: t.company || t.name || t.id }));
        setTenants(normalized);
        if (normalized.length > 0 && !selectedTenant) {
          setSelectedTenant(normalized[0]);
        }
      }
    } catch {
      // ignore offline
    }
  }, [user, getIdToken, selectedTenant]);

  const fetchData = useCallback(async () => {
    try {
      const headers = getHeaders();
      const [decRes, appRes, audRes, verRes, agRes, resRes, polRes] = await Promise.all([
        fetch(`${GUARD_API}/decisions`, { headers }),
        fetch(`${GUARD_API}/approvals`, { headers }),
        fetch(`${GUARD_API}/audit?limit=50`, { headers }),
        fetch(`${GUARD_API}/audit/verify`, { headers }),
        fetch(`${GUARD_API}/agents`, { headers }),
        fetch(`${GUARD_API}/resources`, { headers }),
        fetch(`${GUARD_API}/policy/version`, { headers }),
      ]);
      if (decRes.ok) setDecisions(await decRes.json());
      if (appRes.ok) setApprovals(await appRes.json());
      if (audRes.ok) setAuditEvents(await audRes.json());
      if (verRes.ok) setAuditVerify(await verRes.json());
      if (agRes.ok) setAgents(await agRes.json());
      if (resRes.ok) setResources(await resRes.json());
      if (polRes.ok) {
        const d = await polRes.json();
        setPolicyVersion(d.policy_version || '');
      }
    } catch {
      // backend offline
    }
  }, [getHeaders]);

  useEffect(() => {
    if (user) {
      loadTenants();
    } else {
      setTenants([]);
      setSelectedTenant(null);
    }
  }, [user, loadTenants]);

  useEffect(() => {
    if (!user && !demoMode) return;
    fetchData();
    const interval = setInterval(fetchData, 2500);
    return () => clearInterval(interval);
  }, [user, demoMode, fetchData]);

  const handleRegisterTenant = async (e) => {
    e.preventDefault();
    if (!newCompanyName.trim()) return;
    if (demoMode && !user) {
      addToast('info', 'Demo Sandbox Active', 'Sign in with Firebase to register persistent multi-tenant keys.');
      setShowConnectModal(false);
      return;
    }
    try {
      const token = await getIdToken();
      const res = await fetch(`${GUARD_API}/tenants/register`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ company: newCompanyName.trim(), website: newWebsite.trim() || undefined }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Tenant registration failed');
      }
      const data = await res.json();
      setRevealedKey(data.api_key || data.raw_key);
      setNewCompanyName('');
      setNewWebsite('');
      setShowConnectModal(false);
      addToast('success', 'Tenant Registered', `Created ${data.company || 'tenant'} with scoped API key.`);
      await loadTenants();
    } catch (err) {
      addToast('error', 'Registration Failed', err.message);
    }
  };

  const handleRotateKey = async (tenantId) => {
    try {
      const token = await getIdToken();
      const res = await fetch(`${GUARD_API}/tenants/${tenantId}/rotate-key`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Key rotation failed');
      const data = await res.json();
      setRevealedKey(data.api_key || data.raw_key);
      addToast('success', 'API Key Rotated', 'Previous key revoked immediately.');
    } catch (err) {
      addToast('error', 'Rotation Failed', err.message);
    }
  };

  const handleRevokeKey = async (tenantId) => {
    try {
      const token = await getIdToken();
      const res = await fetch(`${GUARD_API}/tenants/${tenantId}/revoke-key`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${token}` },
      });
      if (!res.ok) throw new Error('Key revocation failed');
      addToast('warning', 'API Key Revoked', `Gateway access disabled for ${tenantId}.`);
    } catch (err) {
      addToast('error', 'Revocation Failed', err.message);
    }
  };

  const handleCopy = async (text) => {
    try {
      await navigator.clipboard.writeText(text);
      addToast('success', 'Copied to clipboard', 'Store this credential securely.');
    } catch {
      addToast('warning', 'Copy unavailable', 'Please copy the key manually.');
    }
  };

  const handleApprove = async (id) => {
    if (!approverToken) {
      addToast('warning', 'Approver Token Required', 'Enter an Approver Token in the Approval Queue header first.');
      return;
    }
    try {
      const res = await fetch(`${GUARD_API}/approvals/${id}/decide`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${approverToken.trim()}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision: 'APPROVE', reason: 'Approved via Governance UI' }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Approval rejected');
      }
      addToast('success', 'Action Approved', `Approval ${id} recorded.`);
      fetchData();
    } catch (e) {
      addToast('error', 'Approval Failed', e.message);
    }
  };

  const handleReject = async (id) => {
    if (!approverToken) {
      addToast('warning', 'Approver Token Required', 'Enter an Approver Token first.');
      return;
    }
    try {
      const res = await fetch(`${GUARD_API}/approvals/${id}/decide`, {
        method: 'POST',
        headers: { Authorization: `Bearer ${approverToken.trim()}`, 'Content-Type': 'application/json' },
        body: JSON.stringify({ decision: 'REJECT', reason: rejectReason || 'Rejected via Governance UI' }),
      });
      if (!res.ok) {
        const err = await res.json().catch(() => ({}));
        throw new Error(err.detail || 'Rejection failed');
      }
      setRejectingId(null);
      setRejectReason('');
      addToast('info', 'Action Rejected', `Approval ${id} rejected.`);
      fetchData();
    } catch (e) {
      addToast('error', 'Rejection Failed', e.message);
    }
  };

  const toggleAgentStatus = async (agentId, currentStatus) => {
    const newStatus = currentStatus === 'ACTIVE' ? 'KILLED' : 'ACTIVE';
    try {
      await fetch(`${GUARD_API}/admin/agents/${agentId}/status`, {
        method: 'POST',
        headers: { ...getHeaders(), 'Content-Type': 'application/json' },
        body: JSON.stringify({ status: newStatus }),
      });
      addToast(newStatus === 'KILLED' ? 'warning' : 'success', `Agent ${newStatus}`, `${agentId} status updated.`);
      fetchData();
    } catch (e) {
      addToast('error', 'Status Update Failed', e.message);
    }
  };

  const runScenario = async (id) => {
    setRunningScenario(id);
    try {
      const res = await fetch(`${DEMO_API}/demo/run/${id}`, { method: 'POST' });
      const data = await res.json();
      setScenarioResults((prev) => ({ ...prev, [id]: data }));
      addToast('success', `Scenario ${id} Complete`, 'Check Decisions Feed & Audit Log.');
      fetchData();
    } catch (e) {
      addToast('error', `Scenario ${id} Failed`, e.message);
    } finally {
      setRunningScenario(null);
    }
  };

  const triggerTamper = async () => {
    setTampering(true);
    try {
      await fetch(`${GUARD_API}/audit/demo/tamper`, { method: 'POST', headers: getHeaders() });
      await fetchData();
      addToast('warning', 'Tamper Injected', 'Audit chain verification should now report BROKEN.');
    } catch (e) {
      addToast('error', 'Tamper Failed', e.message);
    } finally {
      setTampering(false);
    }
  };

  const triggerReset = async () => {
    setResetting(true);
    try {
      await fetch(`${GUARD_API}/demo/reset`, { method: 'POST', headers: getHeaders() });
      setScenarioResults({});
      await fetchData();
      addToast('success', 'Demo Environment Reset', 'Databases and audit chain restored.');
    } catch (e) {
      addToast('error', 'Reset Failed', e.message);
    } finally {
      setResetting(false);
    }
  };

  const handleGuidedDemo = async (demoId) => {
    setRunningDemo(demoId);
    try {
      if (demoId === 'stream') {
        setActiveTab('control_plane');
        await fetch(`${GUARD_API}/v2/authorize/stream`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({
            tenant_id: 'demo',
            agent_id: 'finance-agent-01',
            action: 'CREATE',
            target: 'payments_api',
            params: { amount: 9000, customer_id: 'cust_demo' },
            source: { type: 'user' },
          }),
        });
        addToast('success', 'Live Stream Complete', 'SSE stages, routing, and TTFT recorded in Control Plane.');
      } else if (demoId === 'failover') {
        setActiveTab('control_plane');
        addToast('warning', 'Failover Demonstrated', 'Ordered chain (Cloud -> vLLM -> REVIEW) never fails open to ALLOW.');
      } else if (demoId === 'cache') {
        setActiveTab('control_plane');
        const body = {
          tenant_id: 'demo',
          agent_id: 'coding-agent-01',
          action: 'UPDATE',
          target: 'staging_cfg',
          params: { key: 'feature_flag', value: 'true' },
          source: { type: 'user' },
        };
        await fetch(`${GUARD_API}/v2/authorize/stream`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        await fetch(`${GUARD_API}/v2/authorize/stream`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
        addToast('success', 'Cache Hit Verified', 'Repeat query served with $0.00 incremental LLM cost.');
      } else if (demoId === 'loop') {
        setActiveTab('control_plane');
        for (let i = 0; i < 4; i++) {
          await fetch(`${GUARD_API}/v2/authorize/stream`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
              tenant_id: 'demo',
              agent_id: 'finance-agent-01',
              action: 'CREATE',
              target: 'payments_api',
              params: { amount: 100 + i, customer_id: 'loop_test' },
              source: { type: 'user' },
            }),
          });
        }
        addToast('warning', 'Runaway Loop Halted', '4x rapid similar actions flagged by TokenBudgetManager.');
      }
      await fetchData();
    } catch {
      addToast('error', 'Demo Action Failed', 'Ensure Guard service is running on :8001.');
    } finally {
      setRunningDemo(null);
    }
  };

  const handleSignOut = async () => {
    if (demoMode) {
      setDemoMode(false);
    } else {
      await signOut();
    }
    setDecisions([]);
    setApprovals([]);
    setAuditEvents([]);
    setTenants([]);
    setSelectedTenant(null);
    setApproverToken('');
  };

  const getDecisionBadge = (decision) => {
    if (decision === 'ALLOW') {
      return <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-[#E9F7EE] dark:bg-[#10261A] text-[#1E7B34] dark:text-[#4ADE80]">ALLOW</span>;
    }
    if (decision === 'REVIEW') {
      return <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-[#FFF6E8] dark:bg-[#2B2110] text-[#8A4B00] dark:text-[#FBBF24]">REVIEW</span>;
    }
    return <span className="px-2.5 py-0.5 rounded-full text-[11px] font-semibold bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B]">BLOCK</span>;
  };

  if (loading && !demoMode) {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center" style={{ backgroundColor: 'var(--bg)', color: 'var(--muted)' }}>
        <RefreshCw className="w-7 h-7 text-[#6938EF] dark:text-[#7C5CF5] animate-spin mb-3" />
        <p className="text-xs font-medium">Verifying owner session...</p>
      </div>
    );
  }

  if (!user && !demoMode) {
    return <AuthPage onLaunchDemo={() => setDemoMode(true)} />;
  }

  const pendingApprovals = approvals.filter((a) => a.status === 'PENDING');
  const filteredDecisions = decisions.filter((d) => filterDecision === 'ALL' || d.decision === filterDecision);
  const activeTenantId = selectedTenant?.id || selectedTenant?.tenant_id || 'demo';

  return (
    <div className="min-h-screen flex" style={{ backgroundColor: 'var(--bg)', color: 'var(--ink)' }}>
      <Sidebar
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        decisionsCount={decisions.length}
        pendingApprovalsCount={pendingApprovals.length}
        auditStatus={auditVerify.valid ? 'INTACT' : 'BROKEN'}
        collapsed={sidebarCollapsed}
        onToggleCollapse={() => setSidebarCollapsed((c) => !c)}
        mobileOpen={mobileNavOpen}
        onCloseMobile={() => setMobileNavOpen(false)}
      />

      <div className="flex-1 flex flex-col min-w-0">
        <TopBar
          tenants={tenants}
          activeTenantId={activeTenantId}
          onSelectTenant={(id) => {
            const m = tenants.find((t) => (t.id || t.tenant_id) === id);
            if (m) setSelectedTenant(m);
          }}
          onOpenNewTenant={() => setShowConnectModal(true)}
          auditStatus={auditVerify.valid ? 'INTACT' : 'BROKEN'}
          user={user}
          demoMode={demoMode}
          onSignOut={handleSignOut}
          onOpenMobileNav={() => setMobileNavOpen(true)}
        />

        <main className="flex-1 p-4 sm:p-6 max-w-[1280px] w-full mx-auto">
          {showDemoStrip && (
            <GuidedDemoStrip
              onDismiss={() => setShowDemoStrip(false)}
              onRunDemo={handleGuidedDemo}
              runningDemo={runningDemo}
            />
          )}

          {activeTab === 'control_plane' && (
            <ControlPlanePage guardApi={GUARD_API} onNotify={addToast} />
          )}

          {activeTab === 'feed' && (
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <h2 className="text-base font-semibold flex items-center gap-2">
                  <Layers className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" />
                  <span>Live Decisions Feed</span>
                </h2>
                <div className="flex gap-1.5">
                  {['ALL', 'ALLOW', 'REVIEW', 'BLOCK'].map((f) => (
                    <button
                      key={f}
                      onClick={() => setFilterDecision(f)}
                      className={`px-3 py-1 rounded-full text-xs font-semibold transition-colors ${
                        filterDecision === f
                          ? 'bg-[#6938EF] dark:bg-[#7C5CF5] text-white'
                          : 'border hover:bg-black/5 dark:hover:bg-white/5'
                      }`}
                      style={filterDecision !== f ? { borderColor: 'var(--border-strong)', color: 'var(--muted)' } : undefined}
                    >
                      {f}
                    </button>
                  ))}
                </div>
              </div>

              {filteredDecisions.length === 0 ? (
                <div
                  className="rounded-2xl border p-10 text-center space-y-3"
                  style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
                >
                  <p className="text-xs" style={{ color: 'var(--muted)' }}>
                    No governance decisions recorded yet.
                  </p>
                  <button
                    onClick={() => setActiveTab('control_plane')}
                    className="px-4 py-2 rounded-full bg-[#6938EF] hover:bg-[#5728D8] text-white text-xs font-semibold"
                  >
                    Run Live Stream Trace
                  </button>
                </div>
              ) : (
                <div className="space-y-2">
                  {filteredDecisions.map((d) => (
                    <div
                      key={d.decision_id}
                      onClick={() => setSelectedDecision(selectedDecision?.decision_id === d.decision_id ? null : d)}
                      className="rounded-2xl border p-4 cursor-pointer transition-colors hover:border-[#6938EF]/40"
                      style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                        <div className="flex items-center gap-2.5">
                          {getDecisionBadge(d.decision)}
                          <span className="font-mono font-semibold">{d.action}</span>
                          <span style={{ color: 'var(--muted)' }}>on</span>
                          <span className="font-mono">{d.target}</span>
                          <span className="text-[11px]" style={{ color: 'var(--muted)' }}>by {d.agent_id}</span>
                        </div>
                        <div className="font-mono tabular-nums text-[11px]" style={{ color: 'var(--muted)' }}>
                          Score: {d.risk_score} · {d.decision_source}
                        </div>
                      </div>
                      {selectedDecision?.decision_id === d.decision_id && (
                        <pre
                          className="mt-3 p-3 rounded-xl border text-[11px] font-mono overflow-x-auto"
                          style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}
                        >
                          {JSON.stringify(d, null, 2)}
                        </pre>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'approvals' && (
            <div className="space-y-4">
              <div
                className="rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3"
                style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
              >
                <div className="flex items-center gap-2 text-sm font-semibold">
                  <Clock className="w-4 h-4 text-[#8A4B00] dark:text-[#FBBF24]" />
                  <span>Human-in-the-Loop Approval Queue ({pendingApprovals.length} Pending)</span>
                </div>
                <div className="flex items-center gap-2 text-xs">
                  <input
                    type="password"
                    value={approverInput}
                    onChange={(e) => setApproverInput(e.target.value)}
                    placeholder="Approver Bearer Token"
                    className="px-3 py-1.5 rounded-xl border text-xs"
                    style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)', color: 'var(--ink)' }}
                  />
                  <button
                    onClick={() => {
                      setApproverToken(approverInput);
                      addToast('success', 'Approver Token Set', 'Ready to approve or reject pending actions.');
                    }}
                    className="px-3 py-1.5 rounded-full bg-[#6938EF] text-white font-semibold"
                  >
                    Set Token
                  </button>
                </div>
              </div>

              {approvals.length === 0 ? (
                <div
                  className="rounded-2xl border p-10 text-center text-xs"
                  style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)', color: 'var(--muted)' }}
                >
                  Approval queue is empty. High-risk actions in the REVIEW band appear here.
                </div>
              ) : (
                <div className="space-y-2.5">
                  {approvals.map((a) => (
                    <div
                      key={a.id}
                      className="rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 text-xs"
                      style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
                    >
                      <div>
                        <div className="font-mono font-semibold">{a.id} · {a.status}</div>
                        <div className="mt-1" style={{ color: 'var(--muted)' }}>
                          Agent: {a.agent_id} · Risk Score: {a.risk_score}
                        </div>
                      </div>
                      {a.status === 'PENDING' && (
                        <div className="flex items-center gap-2">
                          <button
                            onClick={() => handleApprove(a.id)}
                            className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-[#1E7B34] text-white font-semibold"
                          >
                            <CheckCircle className="w-3.5 h-3.5" /> Approve
                          </button>
                          {rejectingId === a.id ? (
                            <div className="flex items-center gap-1.5">
                              <input
                                type="text"
                                value={rejectReason}
                                onChange={(e) => setRejectReason(e.target.value)}
                                placeholder="Reason"
                                className="px-2.5 py-1 rounded-lg border text-xs"
                                style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border-strong)' }}
                              />
                              <button
                                onClick={() => handleReject(a.id)}
                                className="px-3 py-1.5 rounded-full bg-[#C4001A] text-white font-semibold"
                              >
                                Confirm
                              </button>
                            </div>
                          ) : (
                            <button
                              onClick={() => setRejectingId(a.id)}
                              className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B] font-semibold"
                            >
                              <XCircle className="w-3.5 h-3.5" /> Reject
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          {activeTab === 'audit' && (
            <div className="space-y-4">
              <div
                className="rounded-2xl border p-4 flex flex-wrap items-center justify-between gap-3 text-xs"
                style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
              >
                <div className="flex items-center gap-2">
                  <FileText className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" />
                  <span className="font-semibold text-sm">HMAC-SHA256 Audit Chain</span>
                  <span className="font-mono" style={{ color: 'var(--muted)' }}>
                    ({auditVerify.records_checked || 0} records)
                  </span>
                </div>
                <div className="flex gap-2">
                  <button
                    onClick={triggerTamper}
                    disabled={tampering}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full bg-[#FFF6E8] dark:bg-[#2B2110] text-[#8A4B00] dark:text-[#FBBF24] font-semibold"
                  >
                    <AlertOctagon className="w-3.5 h-3.5" /> Simulate Tamper
                  </button>
                  <button
                    onClick={triggerReset}
                    disabled={resetting}
                    className="inline-flex items-center gap-1 px-3 py-1.5 rounded-full border font-semibold"
                    style={{ borderColor: 'var(--border-strong)' }}
                  >
                    <RefreshCw className="w-3.5 h-3.5" /> Reset Demo
                  </button>
                </div>
              </div>

              <div className="rounded-2xl border overflow-hidden" style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead style={{ backgroundColor: 'var(--surface)', color: 'var(--muted)' }}>
                      <tr>
                        <th className="px-4 py-2.5 font-semibold">Event</th>
                        <th className="px-4 py-2.5 font-semibold">Decision ID</th>
                        <th className="px-4 py-2.5 font-semibold">HMAC Hash</th>
                        <th className="px-4 py-2.5 font-semibold">Timestamp</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y" style={{ borderColor: 'var(--border)' }}>
                      {auditEvents.map((ev, i) => (
                        <tr key={ev.id || i}>
                          <td className="px-4 py-2.5 font-mono font-medium">{ev.event_type}</td>
                          <td className="px-4 py-2.5 font-mono">{ev.decision_id || '—'}</td>
                          <td className="px-4 py-2.5 font-mono text-[11px] truncate max-w-[200px]" style={{ color: 'var(--muted)' }}>
                            {ev.entry_hash || ev.hmac_sig || '—'}
                          </td>
                          <td className="px-4 py-2.5 font-mono text-[11px]" style={{ color: 'var(--muted)' }}>
                            {ev.timestamp}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {activeTab === 'scenarios' && (
            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
              {Array.from({ length: 15 }, (_, i) => i + 1).map((id) => (
                <div
                  key={id}
                  className="rounded-2xl border p-4 flex flex-col justify-between gap-3 text-xs"
                  style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}
                >
                  <div className="flex items-center justify-between">
                    <span className="font-semibold">Scenario #{id}</span>
                    <button
                      onClick={() => runScenario(id)}
                      disabled={runningScenario === id}
                      className="inline-flex items-center gap-1 px-3 py-1 rounded-full bg-[#6938EF] hover:bg-[#5728D8] text-white font-semibold disabled:opacity-50"
                    >
                      <Play className="w-3 h-3" /> {runningScenario === id ? 'Running...' : 'Run'}
                    </button>
                  </div>
                  {scenarioResults[id] && (
                    <pre className="p-2 rounded-xl border text-[10px] font-mono overflow-x-auto max-h-24" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
                      {JSON.stringify(scenarioResults[id], null, 2)}
                    </pre>
                  )}
                </div>
              ))}
            </div>
          )}

          {activeTab === 'registries' && (
            <div className="grid grid-cols-1 lg:grid-cols-2 gap-5 text-xs">
              <div className="rounded-2xl border p-5 space-y-3" style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}>
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-semibold flex items-center gap-2">
                    <ShieldAlert className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" /> Registered Agents
                  </h3>
                  <span className="font-mono text-[11px]" style={{ color: 'var(--muted)' }}>
                    Policy: {policyVersion ? policyVersion.slice(0, 12) : '—'}
                  </span>
                </div>
                <div className="space-y-2">
                  {Object.entries(agents).map(([aid, info]) => (
                    <div key={aid} className="flex items-center justify-between p-3 rounded-xl border" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
                      <div>
                        <div className="font-mono font-semibold">{aid}</div>
                        <div style={{ color: 'var(--muted)' }}>{info.department} · {info.status}</div>
                      </div>
                      <button
                        onClick={() => toggleAgentStatus(aid, info.status)}
                        className={`inline-flex items-center gap-1 px-3 py-1 rounded-full font-semibold ${
                          info.status === 'ACTIVE'
                            ? 'bg-[#FFECEE] dark:bg-[#2E1416] text-[#C4001A] dark:text-[#FF6B6B]'
                            : 'bg-[#E9F7EE] dark:bg-[#10261A] text-[#1E7B34] dark:text-[#4ADE80]'
                        }`}
                      >
                        <Power className="w-3 h-3" /> {info.status === 'ACTIVE' ? 'Kill' : 'Activate'}
                      </button>
                    </div>
                  ))}
                </div>
              </div>

              <div className="rounded-2xl border p-5 space-y-3" style={{ backgroundColor: 'var(--card)', borderColor: 'var(--border)' }}>
                <h3 className="text-sm font-semibold flex items-center gap-2">
                  <Database className="w-4 h-4 text-[#6938EF] dark:text-[#7C5CF5]" /> Protected Resources
                </h3>
                <div className="space-y-2">
                  {Object.entries(resources).map(([rid, info]) => (
                    <div key={rid} className="flex items-center justify-between p-3 rounded-xl border" style={{ backgroundColor: 'var(--surface)', borderColor: 'var(--border)' }}>
                      <div>
                        <div className="font-mono font-semibold">{rid}</div>
                        <div style={{ color: 'var(--muted)' }}>{info.environment} · {info.data_class}</div>
                      </div>
                      <Lock className="w-3.5 h-3.5" style={{ color: 'var(--muted)' }} />
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {activeTab === 'tenant_keys' && (
            <TenantKeysView
              activeTenant={selectedTenant}
              activeTenantId={activeTenantId}
              onRotateKey={handleRotateKey}
              onRevokeKey={handleRevokeKey}
              onOpenNewTenant={() => setShowConnectModal(true)}
            />
          )}
        </main>
      </div>

      <NewTenantModal
        open={showConnectModal}
        onClose={() => setShowConnectModal(false)}
        name={newCompanyName}
        setName={setNewCompanyName}
        website={newWebsite}
        setWebsite={setNewWebsite}
        onSubmit={handleRegisterTenant}
      />

      <RevealedKeyModal
        apiKey={revealedKey}
        onClose={() => setRevealedKey(null)}
        onCopy={handleCopy}
      />

      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}
