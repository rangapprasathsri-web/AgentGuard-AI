import React from 'react';
import {
  Shield, Layers, Clock, FileText, Cpu, Play, Database, Key, X, PanelLeftClose, PanelLeftOpen
} from 'lucide-react';

export default function Sidebar({
  activeTab,
  onSelectTab,
  decisionsCount = 0,
  pendingApprovalsCount = 0,
  auditStatus = 'INTACT',
  collapsed = false,
  onToggleCollapse,
  mobileOpen = false,
  onCloseMobile,
}) {
  const sections = [
    {
      title: 'Governance',
      items: [
        { id: 'feed', label: 'Decisions Feed', icon: Layers, badge: decisionsCount },
        {
          id: 'approvals',
          label: 'Approval Queue',
          icon: Clock,
          badge: pendingApprovalsCount,
          highlight: pendingApprovalsCount > 0,
        },
        {
          id: 'audit',
          label: 'Audit Log & Chain',
          icon: FileText,
          dot: auditStatus === 'INTACT' ? 'ok' : 'bad',
        },
      ],
    },
    {
      title: 'Intelligence & Cost',
      items: [
        { id: 'control_plane', label: 'Control Plane', icon: Cpu },
        { id: 'scenarios', label: 'Demo Scenarios', icon: Play, badge: '15' },
      ],
    },
    {
      title: 'Administration',
      items: [
        { id: 'registries', label: 'Agents & Policies', icon: Database },
        { id: 'tenant_keys', label: 'Tenant & API Keys', icon: Key },
      ],
    },
  ];

  const handleSelect = (id) => {
    onSelectTab(id);
    if (onCloseMobile) onCloseMobile();
  };

  const navContent = (
    <div
      className="flex flex-col h-full select-none"
      style={{
        backgroundColor: 'var(--card)',
        borderRight: '1px solid var(--border)',
      }}
    >
      {/* Brand Header */}
      <div
        className="h-14 px-4 flex items-center justify-between shrink-0"
        style={{ borderBottom: '1px solid var(--border)' }}
      >
        <div className="flex items-center gap-2.5 min-w-0">
          <div className="w-8 h-8 rounded-xl bg-[#6938EF]/15 dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#7C5CF5] flex items-center justify-center shrink-0">
            <Shield className="w-4 h-4 stroke-[2.3]" />
          </div>
          {!collapsed && (
            <div className="truncate">
              <div className="text-sm font-bold tracking-tight" style={{ color: 'var(--ink)' }}>
                AgentGuard
              </div>
              <div className="text-[10px] font-medium" style={{ color: 'var(--muted)' }}>
                Control Plane
              </div>
            </div>
          )}
        </div>

        <button
          onClick={onToggleCollapse}
          className="hidden lg:inline-flex p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
          style={{ color: 'var(--muted)' }}
          title={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          aria-label={collapsed ? 'Expand sidebar' : 'Collapse sidebar'}
        >
          {collapsed ? <PanelLeftOpen className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
        </button>

        {mobileOpen && (
          <button
            onClick={onCloseMobile}
            className="lg:hidden p-1.5 rounded-lg hover:bg-black/5 dark:hover:bg-white/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF]"
            style={{ color: 'var(--muted)' }}
            aria-label="Close navigation"
          >
            <X className="w-4 h-4" />
          </button>
        )}
      </div>

      {/* Grouped Navigation */}
      <nav className="flex-1 overflow-y-auto px-2.5 py-4 space-y-5" aria-label="Primary Navigation">
        {sections.map((section) => (
          <div key={section.title}>
            {!collapsed && (
              <div
                className="px-2.5 mb-1.5 text-[10px] font-semibold uppercase tracking-wider"
                style={{ color: 'var(--muted)' }}
              >
                {section.title}
              </div>
            )}
            <div className="space-y-0.5">
              {section.items.map((item) => {
                const Icon = item.icon;
                const isActive = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    onClick={() => handleSelect(item.id)}
                    title={collapsed ? item.label : undefined}
                    className={`w-full flex items-center justify-between px-2.5 py-2 rounded-xl text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#6938EF] ${
                      isActive
                        ? 'bg-[#F3EFFE] dark:bg-[#7C5CF5]/20 text-[#6938EF] dark:text-[#A78BFA]'
                        : 'hover:bg-black/5 dark:hover:bg-white/5'
                    }`}
                    style={!isActive ? { color: 'var(--ink)' } : undefined}
                  >
                    <div className="flex items-center gap-2.5 min-w-0">
                      <Icon
                        className={`w-4 h-4 shrink-0 ${
                          isActive ? 'text-[#6938EF] dark:text-[#7C5CF5]' : ''
                        }`}
                        style={!isActive ? { color: 'var(--muted)' } : undefined}
                      />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </div>

                    {!collapsed && item.badge !== undefined && (
                      <span
                        className={`text-[10px] px-1.5 py-0.5 rounded-full font-mono tabular-nums ${
                          item.highlight
                            ? 'bg-[#FFF6E8] dark:bg-[#2B2110] text-[#8A4B00] dark:text-[#FBBF24] font-semibold'
                            : isActive
                            ? 'bg-[#6938EF]/15 dark:bg-[#7C5CF5]/30 text-[#6938EF] dark:text-[#C4B5FD]'
                            : 'bg-black/5 dark:bg-white/10'
                        }`}
                        style={!item.highlight && !isActive ? { color: 'var(--muted)' } : undefined}
                      >
                        {item.badge}
                      </span>
                    )}

                    {!collapsed && item.dot && (
                      <span
                        className={`w-2 h-2 rounded-full shrink-0 ${
                          item.dot === 'ok' ? 'bg-[#34C759]' : 'bg-[#FF3B30]'
                        }`}
                        title={auditStatus}
                      />
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        ))}
      </nav>
    </div>
  );

  return (
    <>
      {/* Desktop Sidebar */}
      <aside
        className={`hidden lg:block shrink-0 transition-all duration-200 ${
          collapsed ? 'w-16' : 'w-60'
        }`}
      >
        {navContent}
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div className="fixed inset-0 bg-black/50 backdrop-blur-xs" onClick={onCloseMobile} />
          <div className="relative w-64 max-w-[80vw] h-full z-10">{navContent}</div>
        </div>
      )}
    </>
  );
}

