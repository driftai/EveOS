import { createWorkerRequests } from "../worker-request-client.js";

export function createHeightmapWorkerClient() {
  const requests = createWorkerRequests(new URL("./heightmap-worker.js", import.meta.url), {
    label: "Heightmap",
    makeId: sequence => `heightmap-${Date.now().toString(36)}-${sequence}`,
    decode(message) {
      if (message.type === "result") return message;
      throw new Error(message.message || "Heightmap processing failed.");
    },
  });
  return {
    process({ rgba, width, height, settings, onProgress }) {
      const transferable = rgba instanceof Uint8ClampedArray ? rgba : new Uint8ClampedArray(rgba);
      return requests.request(
        { type: "process", rgba: transferable, width, height, settings },
        [transferable.buffer], onProgress,
      );
    },
    dispose: requests.dispose,
  };
}
