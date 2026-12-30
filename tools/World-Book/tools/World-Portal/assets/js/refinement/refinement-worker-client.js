import { createWorkerRequests } from "../worker-request-client.js";

function cloneForTransfer(value, transfers) {
  if (ArrayBuffer.isView(value)) {
    const copy = new value.constructor(value);
    transfers.push(copy.buffer);
    return copy;
  }
  if (Array.isArray(value)) return value.map((item) => cloneForTransfer(item, transfers));
  if (value && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => (
      [key, cloneForTransfer(item, transfers)]
    )));
  }
  return value;
}

export function createRefinementWorker() {
  const requests = createWorkerRequests(new URL("./refinement-worker.js", import.meta.url), {
    label: "Refinement",
    decode(message) {
      if (message.error) throw new Error(message.error);
      return message.result;
    },
  });
  return {
    async run(operation, payload) {
      const transfers = [];
      const transferablePayload = cloneForTransfer(payload, transfers);
      return requests.request({ operation, payload: transferablePayload }, transfers);
    },
    dispose: requests.dispose,
  };
}
