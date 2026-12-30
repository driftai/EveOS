// Shared request lifetime for World Portal's image-processing workers.
// Each client retains its own message contract and transfer ownership.
export function createWorkerRequests(url, { label, decode, makeId = sequence => sequence }) {
  let worker = null, sequence = 0, closed = false;
  const pending = new Map();
  const closedError = () => new Error(`${label} worker was closed.`);

  function failWorker(current, error) {
    if (worker !== current) return;
    worker = null;
    for (const request of pending.values()) request.reject(error);
    pending.clear();
    current?.terminate();
  }

  function ensureWorker() {
    if (worker) return worker;
    const current = new Worker(url, { type: "module" });
    worker = current;
    current.addEventListener("message", (event) => {
      if (worker !== current) return;
      const message = event.data || {};
      const request = pending.get(message.id);
      if (!request) return;
      if (message.type === "progress") {
        request.onProgress?.(message);
        return;
      }
      pending.delete(message.id);
      try { request.resolve(decode(message)); }
      catch (error) { request.reject(error); }
    });
    current.addEventListener("error", event => {
      failWorker(current, event.error || new Error(event.message || `${label} worker failed.`));
    });
    current.addEventListener("messageerror", () => {
      failWorker(current, new Error(`${label} worker result could not be decoded.`));
    });
    return current;
  }

  return {
    request(message, transfers = [], onProgress) {
      if (closed) return Promise.reject(closedError());
      const id = makeId(++sequence);
      return new Promise((resolve, reject) => {
        try {
          const current = ensureWorker();
          pending.set(id, { resolve, reject, onProgress });
          current.postMessage({ ...message, id }, transfers);
        } catch (error) {
          pending.delete(id);
          reject(error);
        }
      });
    },
    dispose() {
      closed = true;
      failWorker(worker, closedError());
    },
  };
}
