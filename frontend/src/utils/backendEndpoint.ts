/** One native-selected public loopback endpoint, initialized before any React client mounts. */
let nativeOrigin: string | undefined;
export const isNative = () => typeof window !== "undefined" && "__TAURI_INTERNALS__" in window;

export async function initializeBackendEndpoint(): Promise<void> {
  if (!isNative()) return;
  const { invoke } = await import("@tauri-apps/api/core");
  const port = await invoke<number>("backend_public_port");
  if (!Number.isInteger(port) || port < 1 || port > 65535) {
    throw new Error("Invalid native backend port");
  }
  nativeOrigin = `http://127.0.0.1:${port}`;
}

export function backendOrigin(): string {
  if (!isNative()) return "";
  if (!nativeOrigin) throw new Error("Native backend endpoint not initialized");
  return nativeOrigin;
}

export function backendWebSocketUrl(): string {
  if (isNative()) return `${backendOrigin().replace("http:", "ws:")}/ws`;
  return `${window.location.protocol === "https:" ? "wss:" : "ws:"}//${window.location.host}/ws`;
}
