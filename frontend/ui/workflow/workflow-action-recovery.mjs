const PREFIX = "secubridge-workflow-pending:";

export function createWorkflowActionRecovery(storage = globalThis.sessionStorage) {
  const memory = new Map();

  function key(projectId) {
    return `${PREFIX}${projectId}`;
  }

  function get(projectId) {
    if (!projectId) return null;
    const storageKey = key(projectId);
    let raw;
    try {
      raw = storage?.getItem(storageKey);
    } catch {}
    raw ??= memory.get(storageKey);
    if (!raw) return null;
    try {
      const value = JSON.parse(raw);
      if (
        value &&
        ["generate", "approve", "reject"].includes(value.action) &&
        typeof value.request?.request_id === "string" &&
        Number.isInteger(value.request?.expected_version) &&
        value.request.expected_version > 0 &&
        value.request.data &&
        typeof value.request.data === "object" &&
        !Array.isArray(value.request.data)
      )
        return value;
    } catch {}
    remove(projectId);
    return null;
  }

  function remove(projectId) {
    const storageKey = key(projectId);
    memory.delete(storageKey);
    try {
      storage?.removeItem(storageKey);
    } catch {}
  }

  function save(projectId, action, request) {
    if (!projectId || !["generate", "approve", "reject"].includes(action))
      return;
    const value = JSON.stringify({ action, request });
    if (value.length > 16000) return;
    const storageKey = key(projectId);
    memory.set(storageKey, value);
    try {
      storage?.setItem(storageKey, value);
    } catch {}
  }

  function clear(projectId, requestId) {
    if (!projectId) return;
    const current = get(projectId);
    if (requestId && current?.request?.request_id !== requestId) return;
    remove(projectId);
  }

  return { get, save, clear };
}
