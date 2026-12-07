import { useEffect, useRef, useState } from "react";
import type { PlannerApi } from "../api/client";
import type { Supply, SupplyRequest } from "../api/types";

// How long after the last keystroke the supply is sent to the server.
const SAVE_DELAY_MS = 400;

interface SupplySaver {
  // Sends the request after a short pause, replacing one still waiting.
  schedule: (request: SupplyRequest) => void;
  // Drops a request still waiting, or one that failed.
  cancel: () => void;
  // Sends a request still waiting or failed now, and answers whether what was sent is saved.
  flush: () => Promise<boolean>;
  // The last send did not succeed; a flush or the next change tries again.
  failed: boolean;
}

// Keeps the supply being typed in step with the server. The server answers with the supply it
// worked out, which goes to `onSupply`; only the latest send is listened to.
export function useSupplySaver(planId: string, api: PlannerApi, onSupply: (supply: Supply) => void): SupplySaver {
  const [failed, setFailed] = useState(false);
  const waiting = useRef<{ request: SupplyRequest; timer: ReturnType<typeof setTimeout> } | null>(null);
  const inFlight = useRef<Promise<boolean>>(Promise.resolve(true));
  // The request the last send failed with, to send again when "Dalej" is clicked.
  const unsaved = useRef<SupplyRequest | null>(null);
  const latest = useRef(0);
  const report = useRef(onSupply);
  report.current = onSupply;
  const send = useRef<(request: SupplyRequest) => Promise<boolean>>(() => inFlight.current);

  send.current = (request) => {
    const call = ++latest.current;
    const sending = api.saveSupply(planId, request).then(
      (plan) => {
        if (call === latest.current && plan.supply !== null) {
          report.current(plan.supply);
          unsaved.current = null;
          setFailed(false);
        }
        return true;
      },
      () => {
        if (call === latest.current) {
          unsaved.current = request;
          setFailed(true);
        }
        return false;
      },
    );
    inFlight.current = sending;
    return sending;
  };

  // What is waiting or failed no longer matters: the fields now say something else.
  function cancel() {
    if (waiting.current !== null) clearTimeout(waiting.current.timer);
    waiting.current = null;
    unsaved.current = null;
    setFailed(false);
  }

  function schedule(request: SupplyRequest) {
    cancel();
    waiting.current = { request, timer: setTimeout(() => void flush(), SAVE_DELAY_MS) };
  }

  function flush(): Promise<boolean> {
    const pending = waiting.current?.request ?? unsaved.current;
    if (pending === null) return inFlight.current;
    cancel();
    return send.current(pending);
  }

  // Leaving with a change still waiting sends it now.
  useEffect(
    () => () => {
      const pending = waiting.current;
      if (pending !== null) {
        clearTimeout(pending.timer);
        void send.current(pending.request);
      }
    },
    [],
  );

  return { schedule, cancel, flush, failed };
}
