// Session storage keeps sign-ins through a page reload or a discarded background tab.
// The browser clears it when the tab closes. The server still decides when a credential expires.
const prefix = "nexus.";

export function readSaved<T>(key: string): T | null {
  try {
    const value = window.sessionStorage.getItem(prefix + key);
    return value === null ? null : JSON.parse(value) as T;
  } catch {
    return null;
  }
}

export function save(key: string, value: unknown) {
  try {
    window.sessionStorage.setItem(prefix + key, JSON.stringify(value));
  } catch {
    // Storage can be blocked or full. The page keeps working from memory.
  }
}

export function forget(key: string) {
  try {
    window.sessionStorage.removeItem(prefix + key);
  } catch {
    // Nothing was saved when storage is blocked.
  }
}
