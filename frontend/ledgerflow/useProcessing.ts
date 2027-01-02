import { createContext, useContext } from "react";
import type { WorkerState, Job } from "./processing";
type Progress = {
  state: WorkerState;
  jobs: Map<string, Job>;
  refresh: () => void;
};
export const Context = createContext<Progress | null>(null);

export function useProcessing() {
  const progress = useContext(Context);
  if (!progress) throw new Error("Processing provider missing");
  return progress;
}
