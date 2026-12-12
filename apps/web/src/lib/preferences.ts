/** Only non-draft preferences and the last job ID persist across sessions. */
export const preferences = {
  getItem(key: string) {
    try { return localStorage.getItem(key); } catch { return null; }
  },
  setItem(key: string, value: string | null) {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch { /* Preferences are optional in private browsing. */ }
  },
};
