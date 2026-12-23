import type { ReactNode } from "react";

const icons = {
  arrow: <><path d="M4 12h15"/><path d="m13 6 6 6-6 6"/></>,
  calendar: <><rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18m-13 5h3m3 0h3"/></>,
  message: <path d="M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 3V6a2 2 0 0 1 2-2Zm3 6h8m-8 4h5"/>,
  clock: <><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></>,
  check: <path d="m5 12 5 5L20 7"/>,
  inbox: <><path d="M4 4h16v15H4zM4 12h5l1.5 3h3l1.5-3h5"/></>,
  people: <><circle cx="10" cy="8" r="3"/><path d="M4 20v-2a6 6 0 0 1 12 0v2m1-14a3 3 0 0 1 0 6m1 3a4 4 0 0 1 3 4"/></>,
  chart: <path d="M4 4v16h16M9 15v-4m4 4V7m4 8V5"/>,
  book: <><path d="M4 5a3 3 0 0 1 3-3h12v20H7a3 3 0 0 1-3-3V5Zm0 13a3 3 0 0 1 3-3h12M8 7h7m-7 4h5"/></>,
  settings: <><path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="2" fill="currentColor"/><circle cx="15" cy="17" r="2" fill="currentColor"/></>,
  lock: <><rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3"/></>,
  globe: <><circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/></>,
  refresh: <><path d="M20 11a8 8 0 0 0-14-5L3 9m0-5v5h5m-4 4a8 8 0 0 0 14 5l3-3m-5 0h5v5"/></>,
  exit: <path d="M10 4H5a1 1 0 0 0-1 1v14a1 1 0 0 0 1 1h5m1-8h9m-4-4 4 4-4 4"/>,
  document: <path d="M6 3h8l4 4v14H6zm8 0v5h4M9 12h6m-6 4h6"/>,
};

export type IconName = keyof typeof icons;

export function Icon({ name }: { name: IconName }) {
  return <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor"
    strokeWidth="1.65" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true" focusable="false">
    {icons[name]}
  </svg>;
}

export function IconTile({ name }: { name: IconName }) {
  return <span className="icon-tile"><Icon name={name} /></span>;
}

export function EmptyState({ icon, children }: { icon: IconName; children: ReactNode }) {
  return <div className="empty-state"><IconTile name={icon} /><div>{children}</div></div>;
}
