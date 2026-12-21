import type { RuntimeStatus } from "./types.ts";

const ALLOWED: Record<RuntimeStatus, RuntimeStatus[]> = {
  idle: ["thinking", "failed"],
  thinking: ["acting", "verifying", "completed", "recovering", "failed"],
  acting: ["observing", "failed"],
  observing: ["thinking", "recovering", "failed"],
  recovering: ["thinking", "failed"],
  verifying: ["completed", "recovering", "failed"],
  completed: [],
  failed: [],
};

export interface StateTransition {
  from: RuntimeStatus;
  to: RuntimeStatus;
  reason?: string;
  timestamp: string;
}

export class StateMachine {
  status: RuntimeStatus = "idle";
  history: StateTransition[] = [];

  transition(to: RuntimeStatus, reason?: string): StateTransition {
    if (to === this.status) {
      const same = {
        from: this.status,
        to,
        reason,
        timestamp: new Date().toISOString(),
      };
      this.history.push(same);
      return same;
    }
    if (!ALLOWED[this.status].includes(to)) {
      throw new Error(`非法状态迁移: ${this.status} -> ${to}`);
    }
    const transition = {
      from: this.status,
      to,
      reason,
      timestamp: new Date().toISOString(),
    };
    this.status = to;
    this.history.push(transition);
    return transition;
  }

  isTerminal(): boolean {
    return this.status === "completed" || this.status === "failed";
  }
}
