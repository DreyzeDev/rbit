import type { RbitBridge } from "../shared/types";

declare global {
  interface Window {
    rbit: RbitBridge;
  }
}
export {};
